"""
Field 10 of the disposition report: the chain-of-custody timeline, the overrides and the integrity line.

The timeline merges `audit_logs`, `investigation_events`, `approval_tokens`, the worksheet and case rows, and the
assignment and STR filing records, sorted by time. The integrity line recomputes `DispositionWorksheet.compute_hash()`
over the stored content (and checks its key set is exactly the canonical payload's) and compares it with the stored
worksheet and case hashes. A mismatch is always shown.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import ValidationError

from src.models import DispositionWorksheet
from src.reporting.mappings import parse_iso
from src.reporting.models import AuditEvent, IntegrityField, OverrideEntry
from src.reporting.repo import ThreadBundle, _json, is_redacted

_AUDIT_LABELS = {
    "investigation_requested": "Investigation started",
    "draft_created": "Worksheet drafted",
    "worksheet_edited_hash_invalidated": "Analyst edit (approval tokens voided)",
    "submission_rejected": "Approval attempt refused",
    "disposition_rejected_by_human": "Reviewer rejected the worksheet",
    "case_committed": "Case committed",
    "investigation_reassigned": "Investigation reassigned",
    "str_filing_recorded": "STR filing decision recorded",
    "str_filing_corrected": "STR filing decision corrected",
    "tool_error_recorded": "Tool error",
}
_EVENT_LABELS = {
    "started": "Investigation registered",
    "verification_completed": "Verifier outcome",
    "verification_failed": "Verifier failed (commit blocked)",
    "interrupt_required": "Awaiting human review",
    "error": "Investigation error",
}


def _audit_detail(event_type: str, d: Any) -> str:
    if is_redacted(d) or not isinstance(d, dict):
        return "[REDACTED: right to erasure]" if is_redacted(d) else ""
    if event_type == "investigation_requested":
        return f"mode {d.get('mode')}"
    if event_type == "worksheet_edited_hash_invalidated":
        changed = ", ".join(d.get("fields_changed") or []) or "fields not recorded (pre-dates edit provenance)"
        disp = ""
        if d.get("previous_disposition") and d.get("previous_disposition") != d.get("new_disposition"):
            disp = f"; disposition {d.get('previous_disposition')} -> {d.get('new_disposition')}"
        return f"changed: {changed}{disp}; hash {str(d.get('previous_hash'))[:12]} -> {str(d.get('new_hash'))[:12]}"
    if event_type == "submission_rejected":
        return f"error code {d.get('reason')}"
    if event_type == "case_committed":
        return f"disposition {d.get('disposition')}"
    if event_type == "investigation_reassigned":
        return f"{d.get('from') or 'unassigned'} -> {d.get('to')}" + (f" ({d['reason']})" if d.get("reason") else "")
    if event_type.startswith("str_filing"):
        return f"filed={d.get('filed')} ref={d.get('filing_reference') or '-'} category={d.get('regulatory_category')}"
    if event_type == "tool_error_recorded":
        return str(d.get("error_code") or d.get("tool") or "")
    return ""


def _from_audit(b: ThreadBundle) -> list[AuditEvent]:
    out = []
    for r in b.audit:
        et = str(r["event_type"])
        out.append(AuditEvent(at=str(r["created_at"]), actor=r.get("actor"), event=_AUDIT_LABELS.get(et, et),
                              detail=_audit_detail(et, _json(r.get("details_json"))),
                              payload_hash=r.get("payload_hash"), source="audit_logs"))
    return out


def _event_detail(event: str, p: Any) -> str:
    if not isinstance(p, dict):
        return ""
    if event == "verification_completed":
        return f"status {p.get('status')}"
    if event in ("interrupt_required", "verification_failed"):
        return f"AI recommendation {p.get('recommended_disposition')}, score {p.get('confidence_score')}"
    if event == "started":
        return f"mode {p.get('mode')}"
    return ""


def _from_events(b: ThreadBundle) -> list[AuditEvent]:
    out = []
    for r in b.events:
        ev = str(r["event"])
        if ev not in _EVENT_LABELS:
            continue  # per-tool and per-node progress events are not chain-of-custody entries
        p = _json(r.get("payload_json"))
        out.append(AuditEvent(at=str(r["created_at"]), actor="auditguard_agent", event=_EVENT_LABELS[ev],
                              detail=_event_detail(ev, p),
                              payload_hash=p.get("payload_hash") if isinstance(p, dict) else None,
                              source="investigation_events"))
    return out


def _from_tokens(b: ThreadBundle, now: datetime) -> list[AuditEvent]:
    out = []
    for t in b.tokens:
        out.append(AuditEvent(at=str(t["issued_at"]), actor=t.get("issued_to"), event="Approval token issued",
                              detail=f"to {t.get('issued_to')}, expires {t.get('expires_at') or '-'}",
                              source="approval_tokens"))
        if t.get("consumed_at"):
            by = str(t.get("consumed_by") or "")
            label = "Approval token consumed" if by and not by.startswith(("superseded", "rejected")) else \
                "Approval token voided"
            out.append(AuditEvent(at=str(t["consumed_at"]), actor=by, event=label, detail=f"by {by}",
                                  source="approval_tokens"))
        else:
            exp = parse_iso(t.get("expires_at"))
            if exp is not None and exp <= now:
                out.append(AuditEvent(at=str(t["expires_at"]), actor=None, event="Approval token expired",
                                      source="approval_tokens"))
    return out


def _from_records(b: ThreadBundle) -> list[AuditEvent]:
    out = []
    ws = b.worksheet
    if ws is not None:
        out.append(AuditEvent(at=str(ws["updated_at"]), actor=ws.get("reviewer_id"),
                              event=f"Worksheet state: {ws['status']}",
                              detail=f"revision {ws['revision']}", payload_hash=ws.get("payload_hash"),
                              source="worksheets"))
    marker = next((v for v in (b.state, _json(ws["content_json"]) if ws else None) if is_redacted(v)), None)
    if marker is not None:
        out.append(AuditEvent(at=str(marker.get("redacted_at") or ""), actor=None, event="Erasure applied",
                              detail="customer data erased (right to erasure); content replaced by a marker",
                              source="erasure"))
    return out


def timeline(b: ThreadBundle, now: datetime) -> list[AuditEvent]:
    """Chain of custody, oldest first (ties keep source order)."""
    events = _from_audit(b) + _from_events(b) + _from_tokens(b, now) + _from_records(b)
    return sorted(events, key=lambda e: (parse_iso(e.at) or now).isoformat())


def overrides(ai: Optional[str], final: Optional[str], human: Optional[str], edited_by: Optional[str]) -> list[
        OverrideEntry]:
    out = []
    if ai and final and ai != final:
        out.append(OverrideEntry(kind="analyst_changed_disposition",
                                 detail=f"AI recommended {ai}; {edited_by or 'an analyst'} changed it to {final}"))
    if human == "rejected":
        out.append(OverrideEntry(kind="reviewer_rejected", detail="the reviewer rejected the worksheet"))
    elif human and final and human != final:
        out.append(OverrideEntry(kind="reviewer_differs",
                                 detail=f"final recommendation {final}; reviewer decision {human}"))
    return out


def integrity(b: ThreadBundle, content: Any) -> IntegrityField:
    ws = b.worksheet
    if ws is None:
        return IntegrityField(status="no_worksheet", display="No worksheet stored yet")
    case_hash = b.case.get("payload_hash") if b.case else None
    stored = ws.get("payload_hash")
    if is_redacted(content):
        return IntegrityField(status="redacted", display="Not checkable: content erased (right to erasure)",
                              worksheet_hash=stored, case_hash=case_hash)
    recomputed, detail = None, ""
    if isinstance(content, dict):
        try:
            model = DispositionWorksheet.model_validate({**content, "investigator_agent": "report"})
            recomputed = model.compute_hash()
            payload_keys = set(model.canonical_payload())
            if {k for k, v in content.items() if v is not None or k in payload_keys} != payload_keys:
                detail = "stored content has keys outside the canonical payload"
        except ValidationError as exc:
            detail = f"stored content no longer validates as a worksheet ({exc.error_count()} errors)"
    else:
        detail = "stored content is not a JSON object"
    ok = (recomputed is not None and not detail and recomputed == stored
          and (case_hash is None or case_hash == stored))
    if not ok and not detail:
        detail = "recomputed hash differs from the stored worksheet or case hash"
    return IntegrityField(status="match" if ok else "mismatch",
                          display="✅ match" if ok else "❌ MISMATCH",
                          recomputed_hash=recomputed, worksheet_hash=stored, case_hash=case_hash, detail=detail)
