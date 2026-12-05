"""
`DispositionReport`: the standard AML Investigation Disposition Report, one per investigation thread.

Ten fields, in order, each a typed sub-model that carries its value and, where it matters, where the value came from
and what state it is in. Built only by `src/reporting/builder.py` (read-only over the DB); every renderer consumes this
model and never queries the DB itself. The report lives outside the hashed worksheet: `DispositionWorksheet`'s
canonical payload and hash are untouched.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import Field

from src.core.reporting_policy import AlertCategory
from src.models import StrictModel

REPORT_VERSION = "1.0"
CONFIDENTIALITY_NOTICE = (
    "CONFIDENTIAL - internal compliance record. Must not be disclosed to the customer (tipping-off prohibition)."
)
DRAFT_BANNER = "DRAFT - not a decision"
REDACTED = "[REDACTED: right to erasure]"


class ReportStatus(str, Enum):
    DRAFT = "DRAFT"  # no human decision
    DECIDED = "DECIDED"  # a human decision, but required conditional fields are incomplete (or no committed case)
    FINAL = "FINAL"  # committed case with every required and conditional field satisfied


class AlertIdField(StrictModel):
    alert_id: str
    thread_id: str
    worksheet_id: Optional[str] = None
    case_id: Optional[str] = None
    mode: str


class ScreeningFlag(StrictModel):
    account_id: str
    flag: Literal["sanctions", "pep", "kyc_expired", "kyc_minimal"]


class AlertTypeField(StrictModel):
    category: AlertCategory
    rule: str
    typology: Optional[str] = None
    label: str
    mapped: bool
    screening_flags: list[ScreeningFlag] = Field(default_factory=list)


class RiskScoreField(StrictModel):
    alert_risk_level: Optional[str] = None
    alert_risk_note: str
    assessment_score_pct: Optional[str] = None  # decimal string, e.g. "72.0"
    assessment_label: str
    status: Literal["scored", "not_yet_scored", "redacted"]


class DispositionField(StrictModel):
    ai_recommendation: Optional[str] = None
    ai_recommendation_source: str
    final_recommendation: Optional[str] = None
    human_decision: Optional[str] = None
    human_decision_by: Optional[str] = None
    outcome_code: str
    outcome: str
    is_final_decision: bool
    draft_banner: Optional[str] = None


class RationaleBlock(StrictModel):
    provenance: Literal["AI-drafted", "Analyst-edited", "Analyst notes", "Reviewer notes"]
    text: Optional[str] = None
    author: Optional[str] = None
    at: Optional[str] = None
    note: Optional[str] = None


class RationaleField(StrictModel):
    blocks: list[RationaleBlock] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    verification_status: Optional[str] = None
    key_evidence_ids: list[str] = Field(default_factory=list)


class InvestigatorField(StrictModel):
    investigator: Optional[str] = None
    source: Literal["reassignment", "investigation_requested", "unassigned"]
    display: str
    started_by: Optional[str] = None
    approver: Optional[str] = None
    editor: Optional[str] = None
    four_eyes_warnings: list[str] = Field(default_factory=list)
    reassignments: int = 0


class ResolutionField(StrictModel):
    status: Literal["resolved", "rejected", "not_resolved"]
    label: str
    at_utc: Optional[str] = None
    at_local: Optional[str] = None


class StrFilingField(StrictModel):
    status: Literal["not_applicable", "awaiting_case", "pending", "filed", "not_filed"]
    display: str
    applicable: bool
    filed: Optional[Literal["Y", "N"]] = None
    filing_reference: Optional[str] = None
    filed_on: Optional[str] = None
    not_filed_reason: Optional[str] = None
    recorded_by: Optional[str] = None
    recorded_at: Optional[str] = None
    days_since_commit: Optional[int] = None
    timeline_passage: Optional[str] = None
    timeline_passage_note: Optional[str] = None
    history_count: int = 0


class RegulatoryCategoryField(StrictModel):
    code: Optional[str] = None
    description: Optional[str] = None
    required: bool
    display: str
    reason: Optional[str] = None


class AuditEvent(StrictModel):
    at: str
    actor: Optional[str] = None
    event: str
    detail: str = ""
    payload_hash: Optional[str] = None
    source: Literal["audit_logs", "investigation_events", "approval_tokens", "worksheets", "cases",
                    "investigation_assignments", "str_filings", "erasure"]


class OverrideEntry(StrictModel):
    kind: Literal["analyst_changed_disposition", "reviewer_differs", "reviewer_rejected"]
    detail: str


class IntegrityField(StrictModel):
    status: Literal["match", "mismatch", "no_worksheet", "redacted"]
    display: str
    recomputed_hash: Optional[str] = None
    worksheet_hash: Optional[str] = None
    case_hash: Optional[str] = None
    detail: str = ""


class AuditNotesField(StrictModel):
    timeline: list[AuditEvent] = Field(default_factory=list)
    overrides: list[OverrideEntry] = Field(default_factory=list)
    integrity: IntegrityField
    degraded_evidence: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    tool_error_count: int = 0
    redacted: bool = False


class TextFlag(StrictModel):
    """A free-text block that failed the tipping-off or prohibited-claims check (shown, never dropped)."""

    field: str
    check: Literal["tipping_off", "prohibited_claim"]
    match: str


class FlowPathRow(StrictModel):
    path_id: str
    chain: str
    hop_count: str
    outflow_inr: str
    consolidated_inr: str
    retention_pct: str


class AppendixField(StrictModel):
    """The deterministic fund-flow summary and paths of the old export (Python Decimal, as stored)."""

    total_outflow_inr: Optional[str] = None
    total_consolidated_inr: Optional[str] = None
    consolidated_pct: Optional[str] = None
    total_retained_inr: Optional[str] = None
    retained_pct: Optional[str] = None
    paths: list[FlowPathRow] = Field(default_factory=list)


class DispositionReport(StrictModel):
    report_version: str = REPORT_VERSION
    confidentiality: str = CONFIDENTIALITY_NOTICE
    status: ReportStatus
    generated_at: str
    alert_id: AlertIdField
    alert_type: AlertTypeField
    risk_score: RiskScoreField
    disposition: DispositionField
    rationale: RationaleField
    investigator: InvestigatorField
    resolution: ResolutionField
    str_filing: StrFilingField
    regulatory_category: RegulatoryCategoryField
    audit_notes: AuditNotesField
    text_flags: list[TextFlag] = Field(default_factory=list)
    appendix: AppendixField = Field(default_factory=AppendixField)
    report_hash: str = ""
