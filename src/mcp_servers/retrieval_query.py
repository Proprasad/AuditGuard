"""
Query understanding for compliance-kb (RAG Phase 6): clause references and multi-part decomposition.

* Clause references: "Rule 3 PMLR", "Section 12A", "what does Section 12 of the PMLA require" are matched against
  each passage's structured `clause_number` (and literal passage IDs against `clause_id`). An authority word in
  the query (PMLR, PMLA, RBI, FATF, FIU-IND, Chit) restricts the match to that source. A query that is mainly a
  reference (`reference_centric`: at most 4 other content words) gets its matches ranked first; in a longer,
  descriptive query a reference is one word among many: ranking and abstention are left to the usual signals
  (forcing matches there, or lifting abstention, displaced the passages the agents' case queries need and cost
  the deterministic modes held-out accuracy). A reference-centric match is not abstained on.
* Decomposition: `;`-separated parts are searched on their own and merged with the full query by weighted RRF
  (`retrieval.decomposition_weights`). If some parts find nothing, the evidence is `partial`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import re
from typing import Any

from src.mcp_servers.retrieval_lexicon import _STOPWORDS

_KINDS = {
    "section": "section",
    "sec": "section",
    "rule": "rule",
    "regulation": "regulation",
    "paragraph": "paragraph",
    "para": "paragraph",
    "article": "article",
    "clause": "clause",
    "chapter": "chapter",
    "recommendation": "recommendation",
}
_REF_RE = re.compile(
    r"\b(?P<kind>section|sec\.?|rule|regulation|paragraph|para\.?|article|clause|chapter|recommendation)\s*"
    r"(?P<base>[0-9]{1,4}[A-Za-z]{0,3})(?P<subs>(?:\s*\([0-9A-Za-z]{1,5}\))*)",
    re.IGNORECASE,
)
_SUB_RE = re.compile(r"\(([0-9A-Za-z]{1,5})\)")
# (clause-ID prefix, words that name the source in a query or a document title)
_AUTHORITIES = (
    ("PMLR-", ("pmlr", "pml rules", "maintenance of records")),
    ("PMLA-", ("pmla", "money-laundering act", "money laundering act")),
    ("RBI-", ("rbi", "master direction", "kyc direction")),
    ("FATF-", ("fatf",)),
    ("FIU-", ("fiu-ind", "fiu ind", "fiu")),
    ("CHIT-", ("chit",)),
)


@dataclass(frozen=True)
class ClauseRef:
    kind: str
    base: str
    subs: tuple[str, ...] = ()

    def covers(self, other: ClauseRef) -> bool:
        """`Rule 3` covers `Rule 3(1)(D)`; `Rule 3(1)` covers `Rule 3(1)(D)` but not `Rule 3(2)`."""
        return (
            self.kind == other.kind
            and self.base == other.base
            and other.subs[: len(self.subs)] == self.subs
        )


def clause_refs(text: str) -> list[ClauseRef]:
    """Every clause reference in `text` ("Section 3 & Section 2(1)(u)" gives two)."""
    refs = []
    for m in _REF_RE.finditer(text):
        kind = _KINDS[m.group("kind").lower().rstrip(".")]
        subs = tuple(s.lower() for s in _SUB_RE.findall(m.group("subs") or ""))
        refs.append(ClauseRef(kind, m.group("base").upper(), subs))
    return refs


def _authorities(query: str) -> list[tuple[str, tuple[str, ...]]]:
    low = query.lower()
    return [
        (prefix, words) for prefix, words in _AUTHORITIES if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words)
    ]


MAX_OTHER_WORDS = 4


def reference_centric(query: str) -> bool:
    """True when the query is mainly a clause reference or passage ID ("Rule 3 PMLR", "PMLA-2002-S12-P01")."""
    rest = _REF_RE.sub(" ", query.lower())
    rest = re.sub(r"\b[a-z]+(?:-[0-9a-z]+){2,}\b", " ", rest)  # literal passage IDs
    for _, words in _AUTHORITIES:
        for word in words:
            rest = re.sub(rf"\b{re.escape(word)}\b", " ", rest)
    others = [w for w in re.findall(r"[a-z0-9]+", rest) if len(w) >= 2 and w not in _STOPWORDS]
    return len(others) <= MAX_OTHER_WORDS


def structured_matches(query: str, clauses: Sequence[Any]) -> list[int]:
    """Positions in `clauses` whose clause number (or ID) the query names exactly."""
    low = query.lower()
    refs = clause_refs(query)
    hints = _authorities(query)
    out: list[int] = []
    for pos, clause in enumerate(clauses):
        cid = str(clause.clause_id)
        if len(cid) >= 6 and cid.lower() in low:
            out.append(pos)
            continue
        if not refs:
            continue
        title = str(getattr(clause, "source", "")).lower()
        if hints and not any(cid.startswith(p) or any(w in title for w in words) for p, words in hints):
            continue
        own = clause_refs(str(getattr(clause, "clause_number", "")) or str(getattr(clause, "title", "")))
        if any(ref.covers(mine) for ref in refs for mine in own):
            out.append(pos)
    return out


def promote(ranked: list[tuple[int, float]], matches: list[int], top_k: int) -> list[tuple[int, float]]:
    """Structured matches first (score 1.0, in their ranked order, unranked ones after), then the rest."""
    if not matches:
        return ranked[:top_k]
    wanted = set(matches)
    order = [i for i, _ in ranked if i in wanted] + [i for i in matches if i not in {j for j, _ in ranked}]
    rest = [(i, s) for i, s in ranked if i not in wanted]
    return ([(i, 1.0) for i in order] + rest)[:top_k]


def split_parts(query: str) -> list[str]:
    """The `;`-separated parts worth searching on their own (at most 3, each at least 8 characters)."""
    return [p.strip() for p in query.split(";") if len(p.strip()) >= 8][:3]


SearchFn = Callable[[str, int], tuple[list[Any], bool, str]]


def decomposed(
    query: str, parts: list[str], search: SearchFn, *, top_k: int, rrf_k: int, full_weight: float, part_weight: float
) -> tuple[list[tuple[Any, float]], bool, str, int]:
    """(clauses with merged scores, abstained, reason, parts that found nothing) for a multi-part query.

    The full query keeps single-topic precision; each part adds the passages only it finds (weighted RRF).
    """
    full_hits, _, full_reason = search(query, max(top_k, 8))  # a part can still find what the full query misses
    merged: dict[str, float] = {}
    by_id: dict[str, Any] = {}
    for rank, c in enumerate(full_hits, start=1):
        merged[c.clause_id] = merged.get(c.clause_id, 0.0) + full_weight / (rrf_k + rank)
        by_id[c.clause_id] = c
    empty_parts = 0
    for part in parts:
        hits, abstained, _ = search(part, max(top_k, 6))
        if abstained or not hits:
            empty_parts += 1
            continue
        for rank, c in enumerate(hits, start=1):
            merged[c.clause_id] = merged.get(c.clause_id, 0.0) + part_weight / (rrf_k + rank)
            by_id[c.clause_id] = c
    if not merged:
        return [], True, full_reason, empty_parts
    top = sorted(merged, key=lambda cid: -merged[cid])[:top_k]
    best = max(merged.values()) or 1.0
    return [(by_id[cid], round(merged[cid] / best, 4)) for cid in top], False, "", empty_parts
