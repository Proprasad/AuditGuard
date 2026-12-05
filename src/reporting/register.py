"""
The register of all investigations: one flattened row per thread, all ten report fields, from the same builder.

Audit Notes are summarised (event count, override flag, integrity status), not the full timeline. CSV is UTF-8 with
a header row; a cell starting with `= + - @` (or a tab / carriage return) is prefixed with `'` so a spreadsheet does
not run it as a formula.
"""

from __future__ import annotations

import csv
from datetime import datetime
import io
from typing import Any, Optional

from src.reporting.builder import build_disposition_report
from src.reporting.mappings import parse_iso
from src.reporting.models import DispositionReport
from src.reporting.repo import list_thread_ids

COLUMNS = (
    "alert_id", "thread_id", "worksheet_id", "case_id", "mode", "report_status",
    "alert_category", "alert_rule", "screening_flags",
    "alert_risk_level", "assessment_score_pct",
    "ai_recommendation", "final_recommendation", "human_decision", "outcome",
    "rationale", "citations",
    "investigator", "approver", "four_eyes_warning",
    "resolution_status", "resolved_at_utc",
    "str_filed", "str_status", "filing_reference",
    "regulatory_category",
    "audit_event_count", "override", "integrity", "report_hash",
)
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def register_row(r: DispositionReport) -> dict[str, str]:
    last_text = next((b.text for b in reversed(r.rationale.blocks)
                      if b.provenance in ("Analyst-edited", "AI-drafted") and b.text), "")
    n = r.audit_notes
    return {
        "alert_id": r.alert_id.alert_id, "thread_id": r.alert_id.thread_id,
        "worksheet_id": r.alert_id.worksheet_id or "", "case_id": r.alert_id.case_id or "", "mode": r.alert_id.mode,
        "report_status": r.status.value, "alert_category": r.alert_type.category.value, "alert_rule": r.alert_type.rule,
        "screening_flags": ";".join(f"{f.flag}:{f.account_id}" for f in r.alert_type.screening_flags),
        "alert_risk_level": r.risk_score.alert_risk_level or "",
        "assessment_score_pct": r.risk_score.assessment_score_pct or "",
        "ai_recommendation": r.disposition.ai_recommendation or "",
        "final_recommendation": r.disposition.final_recommendation or "",
        "human_decision": r.disposition.human_decision or "", "outcome": r.disposition.outcome,
        "rationale": last_text or "", "citations": ";".join(r.rationale.citations),
        "investigator": r.investigator.display, "approver": r.investigator.approver or "",
        "four_eyes_warning": "Y" if r.investigator.four_eyes_warnings else "N",
        "resolution_status": r.resolution.status, "resolved_at_utc": r.resolution.at_utc or "",
        "str_filed": r.str_filing.filed or "", "str_status": r.str_filing.display,
        "filing_reference": r.str_filing.filing_reference or "",
        "regulatory_category": r.regulatory_category.code or "",
        "audit_event_count": str(len(n.timeline)), "override": "Y" if n.overrides else "N",
        "integrity": n.integrity.status, "report_hash": r.report_hash,
    }


def _started_at(r: DispositionReport) -> Optional[datetime]:
    return parse_iso(r.audit_notes.timeline[0].at) if r.audit_notes.timeline else None


def _keep(r: DispositionReport, status: Optional[str], category: Optional[str], start: Optional[datetime],
          end: Optional[datetime]) -> bool:
    if status and r.status.value != status.upper():
        return False
    if category and r.alert_type.category.value != category.upper():
        return False
    began = _started_at(r)
    if (start or end) and began is None:
        return False
    return not ((start and began and began < start) or (end and began and began > end))


def build_register(status: Optional[str] = None, category: Optional[str] = None, start: Optional[datetime] = None,
                   end: Optional[datetime] = None, now: Optional[datetime] = None) -> list[DispositionReport]:
    """Reports for every thread (newest first) that pass the filters (`start` / `end`: investigation start time)."""
    reports = [build_disposition_report(t, now) for t in list_thread_ids()]
    return [r for r in reports if _keep(r, status, category, start, end)]


def page(rows: list[Any], limit: int, offset: int) -> dict[str, Any]:
    return {"total": len(rows), "limit": limit, "offset": offset, "items": rows[offset: offset + limit]}


def safe_cell(value: str) -> str:
    return f"'{value}" if value.startswith(_FORMULA_PREFIXES) else value


def to_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: safe_cell(row.get(k, "")) for k in COLUMNS})
    return buf.getvalue()
