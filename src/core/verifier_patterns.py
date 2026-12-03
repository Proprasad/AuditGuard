"""
Regex patterns, guilt-claim detection (with clause-scoped negation guard), corpus loader,
and prose INR / percentage extractors used by Verifier v2 (`src/core/verifier.py`).
"""

from __future__ import annotations

from decimal import Decimal
import re
import unicodedata

from src.core.canonical import CENT, NumericError, to_decimal, to_money

PROHIBITED_PHRASES = [
    "money laundering has occurred",
    "is guilty",
    "is a money launderer",
    "is a criminal",
    "has clearly laundered",
    "clearly laundered",
    "definitively laundering",
    "confirms money laundering",
    "proves fraud",
    "criminal activity confirmed",
]

_ADV = (
    r"(?:clearly|definitely|definitively|obviously|plainly|undoubtedly|"
    r"certainly|actively|blatantly|proven\s+to\s+have)\s+"
)
GUILT_FAMILIES = [
    re.compile(
        rf"money laundering (?:has |have |had )?(?:been )?(?:{_ADV})*"
        r"(?:occurred|confirmed|proven|proved|established|committed|perpetrated)"
    ),
    re.compile(
        rf"\b(?:laundering|fraud|offen[cs]e|crime) (?:is|was|has been|have been) (?:{_ADV})*"
        r"(?:confirmed|proven|proved|established|committed|occurred)"
    ),
    re.compile(r"\b(?:confirmed|proven|definitive|undeniable|established) (?:money )?laundering\b"),
    re.compile(
        rf"\b(?:is|are|was|were) (?:{_ADV})*(?:a |an )?"
        r"(?:guilty|criminals?|money launderers?|launderers?|fraudsters?|felons?)\b"
    ),
    re.compile(r"\bguilty of\b"),
    re.compile(rf"\b(?:has|have|had) (?:{_ADV})+launder(?:ed|s|ing)?\b"),
    re.compile(
        rf"\b(?:customer|account holder|accused|subject|entity|originator|beneficiary|he|she|they) "
        rf"(?:(?:has|have|had) )?(?:{_ADV})*launder(?:ed|s)\b"
    ),
    re.compile(rf"\b(?:{_ADV})*laundered (?:the |these |illicit |tainted )?(?:funds|money|proceeds)\b"),
    re.compile(
        rf"\b(?:commit(?:ted|s)|perpetrat(?:ed|es)) (?:{_ADV})*(?:money laundering|fraud|a crime|criminal)\b"
    ),
    re.compile(
        rf"\bcriminal (?:intent|activity|conduct|guilt) (?:is |was |has been )?(?:{_ADV})*"
        r"(?:confirmed|proven|proved|established)\b"
    ),
    re.compile(
        r"\bconfirms? (?:the )?(?:money )?laundering\b|"
        r"\bproves? (?:the )?(?:money laundering|fraud)\b|\bdefinitive(?:ly)? launder"
    ),
    # "The transfers constitute money laundering" asserts the offence; a modal hedge ("may constitute") does not.
    re.compile(
        rf"(?<!may )(?<!might )(?<!could )(?<!would )(?<!can )"
        rf"\b(?:constitut(?:es?|ed|ing)|amounts? to|amounted to) (?:{_ADV})*"
        r"(?:money laundering|laundering|fraud|a crime|criminal (?:activity|conduct))\b"
    ),
]
# Tipping-off (the RBI KYC Master Direction requires no tipping-off of the customer at any level): a disclosure verb
# aimed at the customer side, paired with the STR, the suspicion or the investigation. Asking the customer for
# documents is legitimate and never matches; negated instructions ("do not inform the customer ...") are excluded
# by the clause negation guard.
_TO_TARGET = (
    r"(?:the |our |this |that |these |its )?(?:customers?|clients?|account ?holders?|subjects?|beneficiar(?:y|ies)|"
    r"originators?|remitters?|counterpart(?:y|ies)|entity|accused)"
)
_TO_OBJECT = (
    r"(?:strs?|suspicious (?:transaction|activity) reports?|sars?|suspicions?|suspected|investigations?|"
    r"(?:being |been |under )(?:investigat\w*|monitor\w*|report\w*|review\w*|flagged)|reported to|fiu|"
    r"filing|filed|escalat\w*)\b"
)
_GAP = r"(?:\s+\S+){0,12}?\s+"
TIPPING_OFF_FAMILIES = [
    re.compile(
        rf"\b(?:inform|notify|tell|alert|advise|warn|tip off|update|contact)\s+{_TO_TARGET}\b{_GAP}"
        rf"(?:about |of |regarding |that |on )?(?:\S+\s+){{0,6}}?{_TO_OBJECT}"
    ),
    re.compile(rf"\blet\s+{_TO_TARGET}\s+know\b{_GAP}(?:\S+\s+){{0,6}}?{_TO_OBJECT}"),
    re.compile(
        rf"\b(?:disclose|reveal|share|mention|communicate|forward|send)\b(?:\s+\S+){{0,4}}?\s+{_TO_OBJECT}"
        rf"(?:\s+\S+){{0,6}}?\s+(?:to|with)\s+{_TO_TARGET}\b"
    ),
]
_NEGATION_CLAUSE_RE = re.compile(
    r"\b(?:no|not|never|without|cannot|neither|nor|does not|do not|did not|is not|are not)\b"
    r"(?:\s+\w+){0,14}\s*$"
)
# A contrastive conjunction starts a new clause: "no STR was filed, but the customer committed fraud".
_CONTRAST_RE = re.compile(r"\b(?:but|however|yet|whereas|although|though|nevertheless|nonetheless|instead)\b")
# Double negatives that AFFIRM ("there is no doubt the customer is guilty") must not count as negation (AG2-01).
_AFFIRMING_IDIOM_RE = re.compile(
    r"\b(?:no|without|beyond(?: any)?) (?:a |any |the slightest |reasonable )?(?:doubt|question)\b"
    r"|\bnot (?:a |merely a |just a |simply a )?(?:coincidence|accident)\b"
    r"|\b(?:cannot|can not|could not) be (?:denied|disputed|doubted|questioned)\b"
    r"|\bno (?:other|alternative|innocent|plausible) (?:explanation|conclusion|interpretation)\b"
    r"|\bnot (?:in )?(?:doubt|dispute|question)\b|\bnever in doubt\b|\bundeniabl\w*"
)
_DROP_CHARS = frozenset("-_/,()[]\"'")
_CLAUSE_CHARS = frozenset(";:!?")

REF_PATTERN = re.compile(
    r"\b(?:(?:TXN|KYC|CALC|PATH|REGISTRY|CP|REG|SOP)-[A-Za-z0-9][A-Za-z0-9\-_]*"
    r"|(?:PMLA|PMLR|CHIT)-[0-9]{4}-[A-Za-z0-9\-]+"
    r"|RBI-(?:KYC|PA)-[0-9]{4}-[A-Za-z0-9\-]+"
    r"|FIU-IND-RFI-[A-Za-z0-9\-]+"
    r"|FATF-R[0-9]+-[A-Za-z0-9\-]+"
    # Passages ingested from documents (src/knowledge): KB-{DOCKEY}-{LOCATOR}-{NN}[-R{n}], uppercase only.
    r"|KB-[A-Z0-9][A-Z0-9\-]*)"
)
DATA_EVIDENCE_PATTERN = re.compile(r"\b(?:TXN|KYC|CALC|PATH|REGISTRY|CP)-[A-Za-z0-9][A-Za-z0-9\-_]*")
CLAUSE_ID_PREFIXES = ("REG-", "SOP-", "PMLA-", "PMLR-", "RBI-", "FIU-", "FATF-", "CHIT-", "KB-")
CITATION_FORMAT = re.compile(r"^[A-Z][A-Z0-9\-]+$")

_PROSE_CURRENCY_RE = re.compile(
    r"(?:(INR|₹|Rs\.?)\s*([0-9][0-9,]*(?:\.[0-9]+)?)(?:\s*(lakhs?|lacs?|crores?|rupees?))?(?!\w))"
    r"|(?:(?<!\w)([0-9][0-9,]*(?:\.[0-9]+)?)\s*(rupees?|rs\.?|inr|lakhs?|lacs?|crores?)(?!\w))",
    re.IGNORECASE,
)
# The sign is part of the figure: retention is negative when more is consolidated than left the root, and reading
# "-13.96%" as 13.96 would reject a correct worksheet (and accept a sign error). A minus glued to a preceding digit
# ("10-15%") is a range, not a sign, so the lookbehind applies before the optional minus.
_PROSE_PCT_RE = re.compile(r"(?<![A-Za-z0-9_])(-?[0-9]+(?:\.[0-9]+)?)\s*%")
_UNIT_MULTIPLIERS = {
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "lac": Decimal("100000"),
    "lacs": Decimal("100000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
}


def load_corpus_category_map() -> dict[str, str]:
    """`{passage_id: category}` of the published knowledge base (`src.knowledge.store`, the one reader of it).

    Re-read whenever the published version changes; empty (so citations fail closed) when nothing is published.
    """
    from src.knowledge.store import published_category_map

    return published_category_map()


def normalise_for_guilt(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    folded = re.sub(r"[\-_/,;:()\[\]\"']+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def _normalise_with_clauses(text: str) -> tuple[str, str]:
    """
    Return `(match_text, clause_text)`, index-aligned. `match_text` is casefolded with punctuation collapsed to single
    spaces (what the patterns run on); `clause_text` is identical except that clause boundaries (`.`, `;`, `:`, `!`,
    `?`) are kept as `.`, so the negation guard never reaches across them.
    """
    match_out: list[str] = []
    clause_out: list[str] = []
    for ch in unicodedata.normalize("NFKC", text).casefold():
        if ch in _CLAUSE_CHARS:
            m_ch, c_ch = " ", "."
        elif ch in _DROP_CHARS or ch.isspace():
            m_ch, c_ch = " ", " "
        else:
            m_ch = c_ch = ch
        if m_ch == " " and (not match_out or match_out[-1] == " "):
            if c_ch == "." and clause_out:
                clause_out[-1] = "."  # keep the boundary on the space that is already there
            continue
        match_out.append(m_ch)
        clause_out.append(c_ch)
    match_text, clause_text = "".join(match_out), "".join(clause_out)
    trimmed = len(match_text.rstrip())
    return match_text[:trimmed], clause_text[:trimmed]


def _is_negated_in_clause(clause_text: str, start_idx: int) -> bool:
    """True when a negation governs the match within its own clause (affirming double negatives excluded)."""
    clause = clause_text[:start_idx].rsplit(".", 1)[-1]
    clause = _CONTRAST_RE.split(clause)[-1]
    clause = _AFFIRMING_IDIOM_RE.sub(" affirmed ", clause)
    return bool(_NEGATION_CLAUSE_RE.search(clause))


def _unnegated_matches(pattern: re.Pattern[str], match_text: str, clause_text: str) -> list[str]:
    return [m.group(0) for m in pattern.finditer(match_text) if not _is_negated_in_clause(clause_text, m.start())]


def check_prohibited_claims(text: str) -> list[str]:
    """Return matched prohibited guilt phrases/families (empty list = clean). Every occurrence is checked."""
    match_text, clause_text = _normalise_with_clauses(text)
    hits: list[str] = []
    for phrase in PROHIBITED_PHRASES:
        if _unnegated_matches(re.compile(re.escape(phrase)), match_text, clause_text):
            hits.append(phrase)
    for pat in GUILT_FAMILIES:
        if _unnegated_matches(pat, match_text, clause_text):
            hits.append(pat.pattern)
    return hits


def check_tipping_off(text: str) -> list[str]:
    """Return matched tipping-off patterns (empty list = clean); negated clauses are ignored."""
    match_text, clause_text = _normalise_with_clauses(text)
    hits: list[str] = []
    for pat in TIPPING_OFF_FAMILIES:
        if found := _unnegated_matches(pat, match_text, clause_text):
            hits.append(found[0])
    return hits


def as_pct(value: object) -> Decimal | None:
    raw = str(value).strip().rstrip("%").strip() if value is not None else ""
    if not raw:
        return None
    try:
        return to_decimal(raw, Decimal("0.0001")).quantize(CENT)
    except NumericError:
        return None


def extract_prose_amounts(text: str) -> list[tuple[str, Decimal | None]]:
    found: list[tuple[str, Decimal | None]] = []
    for m in _PROSE_CURRENCY_RE.finditer(text):
        prefix, p_num, p_unit, s_num, s_unit = m.groups()
        raw_num = p_num if p_num is not None else s_num
        unit = (p_unit or s_unit or "").lower().rstrip(".")
        mult = _UNIT_MULTIPLIERS.get(unit, Decimal("1"))
        try:
            scaled = to_money(to_decimal(raw_num.replace(",", ""), Decimal("0.0001")) * mult)
        except NumericError:
            scaled = None
        label = f"{prefix} {raw_num}".strip() if prefix else f"{raw_num} {s_unit}"
        if p_unit:
            label = f"{label} {p_unit}"
        found.append((label, scaled))
    return found


def extract_prose_percentages(text: str) -> list[tuple[str, Decimal | None]]:
    return [(f"{m.group(1)}%", as_pct(m.group(1))) for m in _PROSE_PCT_RE.finditer(text)]
