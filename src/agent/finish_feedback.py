"""
Repair feedback for a `finish` call the deterministic verifier rejected (C1 and the C2 reporter_critic).

Seen with local `Qwen3.5-9B-OptiQ-4bit` on golden_v3_sg dev (2026-12-04): the model cited the bare stem
`REGISTRY-NONE` for registry lookups that returned `REGISTRY-NONE-ACC-...` IDs, then repeated it in both repairs
because the feedback only said "cite ONLY IDs in known_evidence_ids" and named the field by its internal worksheet
name (`hypotheses[1].explanation`), which the model cannot map back to `benign_hypothesis`; a repair that does not
resend that hypothesis keeps its rejected text (`merge_finish_attempts`).

The feedback therefore names `finish` argument fields, lists for each unresolved ID the gathered IDs it could have
meant, and puts data evidence IDs ahead of regulatory clause IDs. It only informs the model: nothing is rewritten
on its behalf, and the repaired call is verified exactly like the first one.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable
from typing import Any

_FIELD_NAMES = (("hypotheses[0]", "suspicious_hypothesis"), ("hypotheses[1]", "benign_hypothesis"))
_UNRESOLVED_RE = re.compile(r"'([^']+)' not in")
_DATA_PREFIXES = ("TXN-", "TX-", "KYC-", "PATH-", "CALC-", "REGISTRY-", "CP-")
MAX_KNOWN_IDS = 50
MAX_SUGGESTIONS = 6


def finish_field_name(field: str) -> str:
    """Worksheet field (`hypotheses[1].explanation`) -> the `finish` argument the model wrote it in."""
    for internal, public in _FIELD_NAMES:
        if field.startswith(internal):
            return public + field[len(internal) :]
    return field


def _public_error(text: str) -> str:
    for internal, public in _FIELD_NAMES:
        text = text.replace(internal, public)
    return text


def suggest_evidence_ids(ref: str, known: Iterable[str]) -> list[str]:
    """Gathered IDs `ref` may stand for: IDs it is a stem of first, otherwise the closest spellings."""
    pool = sorted({str(k) for k in known})
    stem = ref.rstrip("-")
    extended = [k for k in pool if k != stem and k.startswith(stem + "-")]
    if extended:
        return extended[:MAX_SUGGESTIONS]
    return difflib.get_close_matches(ref, pool, n=MAX_SUGGESTIONS, cutoff=0.75)


def _id_fixes(discrepancies: list[dict[str, Any]], known: list[str]) -> list[dict[str, Any]]:
    fixes: dict[tuple[str, str], dict[str, Any]] = {}
    for d in discrepancies:
        if d.get("code") != "UNRESOLVED_EVIDENCE_ID":
            continue
        m = _UNRESOLVED_RE.search(str(d.get("detail", "")))
        if not m:
            continue
        ref, field = m.group(1), finish_field_name(str(d.get("field", "")))
        if (field, ref) in fixes:
            continue
        options = suggest_evidence_ids(ref, known)
        fixes[(field, ref)] = {
            "field": field,
            "unknown_id": ref,
            "replace_with_one_of": options,
            "note": (
                "not an ID any tool returned: use the full ID for the account the sentence is about, or remove it"
                if options
                else "no gathered evidence has this ID: remove it"
            ),
        }
    return list(fixes.values())


def _ordered_known_ids(known: list[str], suggested: list[str]) -> list[str]:
    data = sorted(k for k in known if k.startswith(_DATA_PREFIXES))
    other = sorted(k for k in known if not k.startswith(_DATA_PREFIXES))
    out = dict.fromkeys([*suggested, *data, *other])
    return list(out)[:MAX_KNOWN_IDS]


def verification_repair_feedback(
    errors: list[str], discrepancies: list[dict[str, Any]], evidence_registry: dict[str, Any]
) -> dict[str, Any]:
    """Tool message payload asking the model to repair a verifier-rejected `finish`."""
    known = [str(k) for k in evidence_registry]
    fixes = _id_fixes(discrepancies, known)
    suggested = [s for f in fixes for s in f["replace_with_one_of"]]
    feedback: dict[str, Any] = {
        "status": "error",
        "error_code": "VERIFICATION_FAILED",
        "errors": [_public_error(e) for e in errors],
    }
    if fixes:
        feedback["evidence_id_fixes"] = fixes
    feedback["known_evidence_ids"] = _ordered_known_ids(known, suggested)
    feedback["instruction"] = (
        "Repair every verification error above: quote ONLY exact INR numbers from tool results, "
        "cite ONLY IDs in known_evidence_ids, copied whole (apply evidence_id_fixes), include retrieved "
        "regulatory_citations, remove any guilt claims, and call `finish` again. Resend every field named in the "
        "errors in full: a field you leave out keeps its rejected text."
    )
    return feedback
