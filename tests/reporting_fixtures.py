"""
SYNTHETIC test fixtures for the disposition report. Nothing here is a real investigation, a human label, a filing or
an approval: each helper drives the real write paths (checkpoint, draft, edit, approval token, commit, rejection) on
the per-test isolated DB only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional
import uuid

from src.core.canonical import utc_now
from src.db import case_repo
from src.db.database import append_audit_log, append_event, get_db, save_checkpoint
from src.models import DispositionDecision, DispositionWorksheet, Hypothesis, HypothesisLabel


def first_alert(offset: int = 0) -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT alert_id, seed_account_id, rule_triggered, initial_amount_inr FROM alerts ORDER BY alert_id "
            "LIMIT 1 OFFSET ?", (offset,)
        ).fetchone()
    return dict(row)


def worksheet_content(alert_id: str, disposition: str, rationale: str, confidence: str = "0.72") -> dict[str, Any]:
    ws = DispositionWorksheet(
        alert_id=alert_id,
        investigator_agent="synthetic-fixture",
        drafted_at="2026-12-01T09:00:00+00:00",
        recommended_disposition=DispositionDecision(disposition),
        recommendation_rationale=rationale,
        confidence_score=Decimal(confidence),
        regulatory_citations=["PMLR-2005-R8-P02"],
        hypotheses=[
            Hypothesis(label=HypothesisLabel.SUSPICIOUS, explanation="synthetic suspicious hypothesis",
                       confidence=Decimal("0.70"), evidence_ids=["TXN-FIX-001", "PATH-FIX-01"]),
            Hypothesis(label=HypothesisLabel.BENIGN, explanation="synthetic benign hypothesis",
                       confidence=Decimal("0.30"), evidence_ids=["KYC-FIX-ROOT"]),
        ],
        missing_evidence=["synthetic: correspondent bank statement"],
        degraded_evidence=["synthetic: registry lookup timed out"],
    )
    return ws.canonical_payload()


def make_thread(
    *,
    mode: str = "c1_single",
    requester: Optional[str] = "analyst",
    disposition: str = "escalate_str",
    rationale: str = "Funds scatter from the root and consolidate along multi-hop paths (synthetic fixture).",
    with_worksheet: bool = True,
    rule: Optional[str] = None,
    alert_offset: int = 0,
) -> dict[str, Any]:
    alert = first_alert(alert_offset)
    if rule is not None:
        with get_db() as conn:
            conn.execute("UPDATE alerts SET rule_triggered = ? WHERE alert_id = ?", (rule, alert["alert_id"]))
    thread_id = f"thr-fix{uuid.uuid4().hex[:8]}"
    state = {
        "thread_id": thread_id,
        "alert": {"alert_id": alert["alert_id"], "rule_name": rule or alert["rule_triggered"],
                  "root_account": alert["seed_account_id"], "network_accounts": [], "risk_level": "high",
                  "total_amount_inr": alert["initial_amount_inr"]},
        "flow_summary": {"total_outflow_inr": "100.00", "total_consolidated_inr": "90.00", "consolidated_pct": "90.0",
                         "total_retained_inr": "10.00", "retained_pct": "10.0"},
        "tool_error_count": 1,
    }
    save_checkpoint(thread_id, alert["alert_id"], mode, "registered", "running", state)
    if requester is not None:
        append_audit_log(thread_id, case_repo.REQUESTED_EVENT, requester, {"alert_id": alert["alert_id"], "mode": mode})
    append_event(thread_id, "started", {"mode": mode})
    fx: dict[str, Any] = {"thread_id": thread_id, "alert_id": alert["alert_id"], "root": alert["seed_account_id"],
                          "worksheet_id": None, "mode": mode}
    if with_worksheet:
        content = worksheet_content(alert["alert_id"], disposition, rationale)
        rec = case_repo.upsert_draft(content, thread_id, 1)
        save_checkpoint(thread_id, alert["alert_id"], mode, "interrupt_required", "interrupt_required", state,
                        worksheet_id=rec["worksheet_id"], payload_hash=rec["payload_hash"])
        append_event(thread_id, "interrupt_required", {"recommended_disposition": disposition,
                                                       "confidence_score": "0.72",
                                                       "payload_hash": rec["payload_hash"]})
        fx.update(worksheet_id=rec["worksheet_id"], content=content)
    return fx


def edit(fx: dict[str, Any], *, disposition: Optional[str] = None, rationale: Optional[str] = None,
         editor: str = "admin") -> dict[str, Any]:
    stored = case_repo.get_worksheet(fx["worksheet_id"])
    assert stored is not None
    content = dict(stored["content"])
    if disposition is not None:
        content["recommended_disposition"] = disposition
    if rationale is not None:
        content["recommendation_rationale"] = rationale
    content.update(edited_by=editor, edited_at=utc_now().isoformat())
    return case_repo.update_worksheet_content(fx["worksheet_id"], content, editor)


def commit(fx: dict[str, Any], reviewer: str = "reviewer", notes: str = "Synthetic reviewer note.") -> dict[str, Any]:
    tok = case_repo.issue_approval_token(fx["thread_id"], fx["worksheet_id"], reviewer)
    result = case_repo.commit_case(fx["worksheet_id"], tok["approval_token"], reviewer, notes, fx["thread_id"])
    fx["case_id"] = result["case_id"]
    return result


def reject(fx: dict[str, Any], reviewer: str = "reviewer", notes: str = "Synthetic: evidence incomplete.") -> None:
    case_repo.mark_rejected(fx["worksheet_id"], reviewer, fx["thread_id"], notes)
