"""
Finish-candidate validation shared by C1 (`loop.py`) and the C2 reporter_critic (`c2_loop.py`, via
`execute_tool_turn_batch`): builds the draft worksheet payload, applies the deterministic pending-evidence
disposition guard (`disposition_guard.py`), and runs Verifier v2 on the result.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from src.agent.disposition_guard import apply_pending_evidence_guard
from src.agent.tools import (
    AgentToolRuntime,
    FinishInvestigationInput,
    build_hypotheses_from_finish,
    format_rationale_with_missing,
)
from src.core.adapters import kyc_summaries
from src.core.canonical import dec_str, to_confidence
from src.core.verifier import verify_worksheet
from src.models import Alert, DispositionDecision, Hypothesis
from src.observability.case_metrics import record_guardrail


def candidate_draft_payload(
    *,
    runtime: AgentToolRuntime,
    alert: Alert,
    thread_id: str,
    disposition: DispositionDecision,
    rationale: str,
    confidence: Decimal,
    hypotheses: list[Hypothesis],
    citations: list[str],
    degraded: list[str],
    missing_evidence: Optional[list[str]] = None,
    status: str = "passed",
    discrepancies: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return {
        "alert_id": alert.alert_id,
        "thread_id": thread_id,
        "recommended_disposition": disposition.value,
        "recommendation_rationale": rationale,
        "confidence_score": dec_str(to_confidence(confidence)),
        "candidate_paths": [p.model_dump(mode="json") for p in runtime.fund_flow_paths[:3]],
        "regulatory_citations": citations,
        "kyc_summaries": kyc_summaries(runtime.kyc_profiles, limit=5),
        "hypotheses": [h.model_dump(mode="json") for h in hypotheses],
        "degraded_evidence": degraded,
        "missing_evidence": list(missing_evidence or []),
        "alert_amount_inr": dec_str(alert.total_amount_inr),
        "verification_status": status,
        "verification_discrepancies": discrepancies or [],
    }


def _resolve_citations(sub: FinishInvestigationInput, runtime: AgentToolRuntime) -> list[str]:
    explicit = list(
        dict.fromkeys(
            [
                *sub.regulatory_citations,
                *sub.suspicious_hypothesis.regulatory_citations,
                *sub.benign_hypothesis.regulatory_citations,
            ]
        )
    )
    if explicit:
        return explicit
    return [str(c["clause_id"]) for c in runtime.regulatory_clauses if c.get("clause_id")][:3]


def validate_finish_candidate(
    runtime: AgentToolRuntime,
    sub: FinishInvestigationInput,
    alert: Alert,
    thread_id: str,
    degraded: list[str],
    *,
    verify: bool = True,
) -> tuple[bool, list[str], dict[str, Any], list[Hypothesis], list[str], list[dict[str, Any]]]:
    """
    Run Verifier v2 (`verify_worksheet` with `calc_log`) on every finish candidate.
    Even when `verify=False` (E4 `no_verifier`), checks execute and discrepancies are returned;
    the caller decides whether to gate/repair (`verify=True`) or pass through (`verify=False`).
    """
    _ = verify  # gate enforcement happens in `handle_finish_attempt` / `persist_verified_worksheet`
    disp, conf, rationale = format_rationale_with_missing(sub)
    guard = apply_pending_evidence_guard(
        disp,
        rationale,
        sub.missing_evidence,
        runtime.kyc_profiles,
        runtime.evidence_registry,
        root_account=runtime.root_account,
        transactions=runtime.transactions,
        paths=runtime.fund_flow_paths,
        degraded=degraded,
    )
    if guard.applied:
        record_guardrail("disposition", "deferred", f"{disp.value} -> {guard.disposition.value}")
    disp, rationale = guard.disposition, guard.rationale
    hyps = build_hypotheses_from_finish(sub)
    citations = _resolve_citations(sub, runtime)
    errors: list[str] = []

    non_clause_ids = [k for k in runtime.evidence_registry if not str(k).startswith(("REG-", "SOP-"))]
    if non_clause_ids and not (hyps[0].evidence_ids or hyps[1].evidence_ids):
        errors.append("MISSING_HYPOTHESIS_EVIDENCE_IDS: hypotheses must cite at least one gathered evidence ID")

    payload = candidate_draft_payload(
        runtime=runtime,
        alert=alert,
        thread_id=thread_id,
        disposition=disp,
        rationale=rationale,
        confidence=conf,
        hypotheses=hyps,
        citations=citations,
        degraded=degraded,
        missing_evidence=guard.missing_evidence,
    )
    vr = verify_worksheet(payload, runtime.evidence_registry, calc_log=runtime.calc_log)
    discrepancies = [d.model_dump() for d in vr.discrepancies]
    if not vr.passed:
        errors.extend(vr.errors)
    return (len(errors) == 0), errors, payload, hyps, citations, discrepancies
