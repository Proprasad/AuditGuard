"""
Human-entered records behind the disposition report: reassignment of an investigation and the STR filing decision.

AuditGuard never files anything with FIU-IND. An STR filing record is a human's account of a filing (or a decision not
to file) made outside the system. The rules below are enforced server-side; identity always comes from the JWT, never
from the request body. Writes are append-only and audited (src/db/report_repo.py).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal, Optional

from pydantic import Field, field_validator

from src.config import get_policy
from src.db import report_repo
from src.models import StrictModel
from src.reporting.mappings import normalise_disposition, screen_text
from src.reporting.repo import load_bundle, thread_for_case


class RecordError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code, self.code, self.message = status_code, code, message


class AssignmentRequest(StrictModel):
    assignee: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=1000)


class StrFilingRequest(StrictModel):
    filed: Literal["Y", "N"]
    filing_reference: Optional[str] = Field(default=None, max_length=256)
    filed_on: Optional[date] = None
    regulatory_category: Optional[str] = Field(default=None, max_length=32)
    category_reason: Optional[str] = Field(default=None, max_length=1000)
    not_filed_reason: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("filing_reference", "regulatory_category", "category_reason", "not_filed_reason")
    @classmethod
    def _trim(cls, v: Optional[str]) -> Optional[str]:
        return (v.strip() or None) if v is not None else None


def _guard_text(field: str, text: Optional[str]) -> None:
    hits = screen_text(text)
    if hits:
        raise RecordError(422, "TEXT_SCREENING_FAILED", f"{field} failed the {hits[0][0]} check: {hits[0][1]!r}")


def reassign(thread_id: str, req: AssignmentRequest, actor: str) -> dict[str, Any]:
    bundle = load_bundle(thread_id)
    if bundle is None:
        raise RecordError(404, "THREAD_NOT_FOUND", f"thread {thread_id} not found")
    assignee = req.assignee.strip()
    if not report_repo.known_user(assignee):
        raise RecordError(422, "UNKNOWN_ASSIGNEE", f"{assignee!r} is not a known user")
    _guard_text("reason", req.reason)
    started = next((str(r["actor"]) for r in bundle.audit if r["event_type"] == "investigation_requested"), None)
    previous = str(bundle.assignments[-1]["assignee"]) if bundle.assignments else started
    if previous == assignee:
        raise RecordError(409, "ALREADY_ASSIGNED", f"the investigation is already assigned to {assignee}")
    return report_repo.record_assignment(thread_id, assignee, previous, actor, req.reason.strip())


def _validate_filing(req: StrFilingRequest, disposition: Optional[str], committed_at: str) -> dict[str, Any]:
    rep = get_policy().reporting
    if req.regulatory_category is not None and req.regulatory_category not in rep.regulatory_categories:
        raise RecordError(422, "UNKNOWN_REGULATORY_CATEGORY",
                          f"regulatory_category must be one of {sorted(rep.regulatory_categories)}")
    if req.filed == "Y":
        if disposition != "escalate_str":
            raise RecordError(422, "FILING_NOT_APPLICABLE", "an STR can be recorded as filed only on an escalated case")
        if not req.filing_reference or not req.filed_on:
            raise RecordError(422, "FILING_DETAILS_REQUIRED", "filed=Y requires filing_reference and filed_on")
        if len(req.filing_reference) > rep.filing_reference_max_length:
            raise RecordError(422, "FILING_REFERENCE_TOO_LONG",
                              f"filing_reference is limited to {rep.filing_reference_max_length} characters")
        if req.regulatory_category is None:
            raise RecordError(422, "REGULATORY_CATEGORY_REQUIRED", "filed=Y requires regulatory_category")
        if req.regulatory_category != rep.str_regulatory_category and not req.category_reason:
            raise RecordError(422, "CATEGORY_REASON_REQUIRED",
                              f"a filed STR is recorded as {rep.str_regulatory_category} unless a reason is given")
        committed = datetime.fromisoformat(committed_at).date()
        if req.filed_on < committed or req.filed_on > datetime.now(timezone.utc).date():
            raise RecordError(422, "FILED_ON_OUT_OF_RANGE", "filed_on must lie between the commit date and today")
    elif disposition == "escalate_str" and not req.not_filed_reason:
        raise RecordError(422, "NOT_FILED_REASON_REQUIRED", "filed=N on an escalated case requires not_filed_reason")
    for field in ("category_reason", "not_filed_reason"):
        _guard_text(field, getattr(req, field))
    out = req.model_dump(mode="json")
    if req.filed == "N":
        out.update(filing_reference=None, filed_on=None)
    return out


def record_str_filing(case_id: str, req: StrFilingRequest, actor: str) -> dict[str, Any]:
    thread_id = thread_for_case(case_id)
    bundle = load_bundle(thread_id) if thread_id else None
    if bundle is None or bundle.case is None or bundle.case["case_id"] != case_id:
        raise RecordError(404, "CASE_NOT_FOUND", f"committed case {case_id} not found")
    filing = _validate_filing(req, normalise_disposition(bundle.case["disposition"]), str(bundle.case["committed_at"]))
    return report_repo.record_filing(case_id, str(thread_id), filing, actor)
