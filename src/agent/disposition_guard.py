"""
Deterministic disposition guard applied to every LLM `finish` (C1 and the C2 reporter_critic), 2026-12-01.

When a fetched KYC profile records evidence still outstanding (a correspondent bank statement, a KYC refresh), the
file is known to be incomplete, so neither an STR escalation nor a benign closure can rest on it yet: the worksheet is
deferred to `request_info`. C0 and the rule engine already decide this way (`find_pending_documents` /
`_has_critical_gap`); a local 9B model ignored the same rule when it was only stated in its prompt.

A sanctions hit stays decisive (as in the rule engine). The override is never silent: the rationale says what the model
recommended and why it was deferred, and the outstanding item is added to `missing_evidence`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.core.corroboration import find_pending_documents
from src.models import DispositionDecision

GUARD_PREFIX = "Disposition guard:"


@dataclass(frozen=True)
class GuardResult:
    disposition: DispositionDecision
    rationale: str
    missing_evidence: list[str]
    applied: bool


def apply_pending_evidence_guard(
    disposition: DispositionDecision,
    rationale: str,
    missing_evidence: Sequence[str],
    profiles: Sequence[Mapping[str, Any]],
    evidence_registry: Mapping[str, Any],
) -> GuardResult:
    """Defer an escalate/close recommendation to request_info while the KYC file records outstanding evidence."""
    unchanged = GuardResult(disposition, rationale, list(missing_evidence), applied=False)
    if disposition == DispositionDecision.REQUEST_INFO or any(bool(k.get("sanctions_flag")) for k in profiles):
        return unchanged
    pending = find_pending_documents(profiles)
    if not pending:
        return unchanged
    items: list[str] = []
    for entry in pending:
        acc, _, what = entry.partition(": ")
        kyc_id = f"KYC-{acc}"
        items.append(f"{what} ({kyc_id})" if kyc_id in evidence_registry else what)
    listed = "; ".join(items)
    note = (
        f"{GUARD_PREFIX} the KYC file records outstanding evidence ({listed}). The model recommended "
        f"{disposition.value}; the case is deferred to request_info until that evidence is received."
    )
    extra = [f"Outstanding evidence recorded in the KYC file: {item}" for item in items]
    return GuardResult(
        DispositionDecision.REQUEST_INFO,
        f"{rationale} {note}",
        [*missing_evidence, *[e for e in extra if e not in missing_evidence]],
        applied=True,
    )
