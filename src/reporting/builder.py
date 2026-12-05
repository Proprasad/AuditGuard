"""
`build_disposition_report(thread_id)`: the AML Investigation Disposition Report, as a deterministic render of stored
data. It only reads (src/reporting/repo.py), makes no LLM or network call, and changes nothing.

Field rules: docs/audit/DISPOSITION_REPORT_PLAN.md. The status (DRAFT / DECIDED / FINAL) is computed here, never
stored. The report hash is a SHA-256 over the canonical JSON of the report without `generated_at` and the hash.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Optional

from src.config import get_policy
from src.core.canonical import canonical_sha256
from src.reporting import audit_trail
from src.reporting.mappings import (
    alert_category,
    category_label,
    local_time,
    normalise_disposition,
    parse_iso,
    report_outcome,
    screen_text,
)
from src.reporting.models import (
    DRAFT_BANNER,
    REDACTED,
    AlertIdField,
    AppendixField,
    AlertTypeField,
    AuditNotesField,
    DispositionField,
    DispositionReport,
    FlowPathRow,
    InvestigatorField,
    RationaleBlock,
    RationaleField,
    RegulatoryCategoryField,
    ReportStatus,
    ResolutionField,
    RiskScoreField,
    ScreeningFlag,
    StrFilingField,
    TextFlag,
)
from src.reporting.repo import ThreadBundle, _json, corpus_passage, is_redacted, load_bundle

ASSESSMENT_LABEL = "the model's assessment score for the recommended disposition (not calibrated)"
RISK_NOTE = "set for every alert at intake; the source alert data carries no risk level"


class ReportNotFound(LookupError):
    pass


def _ctx(b: ThreadBundle) -> dict[str, Any]:
    """Derived facts shared by several fields."""
    content = _json(b.worksheet["content_json"]) if b.worksheet else None
    state = b.state if isinstance(b.state, dict) else {}
    ws_state = state.get("worksheet") if isinstance(state.get("worksheet"), dict) else {}
    usable = content if isinstance(content, dict) and not is_redacted(content) else None
    rejected = b.worksheet is not None and b.worksheet.get("status") == "rejected"
    human = normalise_disposition(b.case["disposition"]) if b.case else ("rejected" if rejected else None)
    edits = [r for r in b.audit if r["event_type"] == "worksheet_edited_hash_invalidated"]
    return {"content": content, "usable": usable, "state": state, "ws_state": ws_state, "rejected": rejected,
            "human": human, "edits": edits, "redacted": is_redacted(content) or is_redacted(b.state)}


def _terminal_event(b: ThreadBundle) -> Optional[dict[str, Any]]:
    for r in b.events:
        if r["event"] in ("interrupt_required", "verification_failed"):
            p = _json(r.get("payload_json"))
            if isinstance(p, dict) and p.get("recommended_disposition"):
                return p
    return None


def _alert_id(b: ThreadBundle) -> AlertIdField:
    cp = b.checkpoint
    return AlertIdField(alert_id=str(cp["alert_id"]), thread_id=str(cp["thread_id"]),
                        worksheet_id=(b.worksheet or {}).get("worksheet_id") or cp.get("worksheet_id"),
                        case_id=(b.case or {}).get("case_id"), mode=str(cp["mode"]))


def _alert_type(b: ThreadBundle, c: dict[str, Any]) -> AlertTypeField:
    alert = c["state"].get("alert") if isinstance(c["state"].get("alert"), dict) else {}
    rule = str((b.alert_row or {}).get("rule_triggered") or alert.get("rule_name") or "UNKNOWN")
    category, typology, mapped = alert_category(rule)
    flags: list[ScreeningFlag] = []
    for cust in b.customers:
        acc = str(cust["account_id"])
        if cust.get("sanctions_flag"):
            flags.append(ScreeningFlag(account_id=acc, flag="sanctions"))
        if cust.get("pep_flag"):
            flags.append(ScreeningFlag(account_id=acc, flag="pep"))
        tier = str(cust.get("kyc_tier") or "").upper()
        if tier in ("EXPIRED", "MINIMAL"):
            flags.append(ScreeningFlag(account_id=acc, flag="kyc_expired" if tier == "EXPIRED" else "kyc_minimal"))
    return AlertTypeField(category=category, rule=rule, typology=typology, mapped=mapped,
                          label=category_label(category, typology, rule), screening_flags=flags)


def _pct(value: Any) -> Optional[str]:
    try:
        return format((Decimal(str(value)) * 100).quantize(Decimal("0.1")), "f")
    except (InvalidOperation, ValueError):
        return None


def _risk(c: dict[str, Any]) -> RiskScoreField:
    alert = c["state"].get("alert") if isinstance(c["state"].get("alert"), dict) else {}
    level = str(alert["risk_level"]).upper() if alert.get("risk_level") else None
    if c["redacted"] and c["usable"] is None:
        return RiskScoreField(alert_risk_level=level, alert_risk_note=RISK_NOTE, assessment_label=ASSESSMENT_LABEL,
                              status="redacted")
    src = c["usable"] or c["ws_state"] or {}
    score = _pct(src.get("confidence_score")) if src.get("confidence_score") is not None else None
    return RiskScoreField(alert_risk_level=level, alert_risk_note=RISK_NOTE, assessment_score_pct=score,
                          assessment_label=ASSESSMENT_LABEL if score is not None else "Not yet scored",
                          status="scored" if score is not None else "not_yet_scored")


def _ai_recommendation(b: ThreadBundle, c: dict[str, Any]) -> tuple[Optional[str], str]:
    term = _terminal_event(b)
    if term is not None:
        return normalise_disposition(term["recommended_disposition"]), "investigation_events (as drafted)"
    first = next((_json(r.get("details_json")) for r in c["edits"]), None)
    if isinstance(first, dict) and first.get("previous_disposition"):
        return normalise_disposition(first["previous_disposition"]), "audit_logs (first edit)"
    if c["usable"] and not c["edits"]:
        return normalise_disposition(c["usable"].get("recommended_disposition")), "worksheet (never edited)"
    return None, "not recorded"


def _disposition(b: ThreadBundle, c: dict[str, Any]) -> DispositionField:
    ai, ai_src = _ai_recommendation(b, c)
    final = normalise_disposition((c["usable"] or {}).get("recommended_disposition")) if c["usable"] else None
    human = c["human"]
    code, text = report_outcome(human)
    by = (b.case or {}).get("approver_id") or ((b.worksheet or {}).get("reviewer_id") if c["rejected"] else None)
    return DispositionField(ai_recommendation=ai, ai_recommendation_source=ai_src, final_recommendation=final,
                            human_decision=human, human_decision_by=by, outcome_code=code, outcome=text,
                            is_final_decision=human is not None, draft_banner=None if human else DRAFT_BANNER)


def _rationale(b: ThreadBundle, c: dict[str, Any]) -> RationaleField:
    u = c["usable"]
    if u is None:
        text = REDACTED if c["redacted"] else None
        return RationaleField(blocks=[RationaleBlock(provenance="AI-drafted", text=text,
                                                     note=None if text else "no worksheet yet")])
    blocks: list[RationaleBlock] = []
    if u.get("edited_by"):
        first = next((_json(r.get("details_json")) for r in c["edits"]), None)
        original = first.get("previous_rationale") if isinstance(first, dict) else None
        blocks.append(RationaleBlock(provenance="AI-drafted", text=original, note=None if original else
                                     "original AI rationale not recorded (the edit pre-dates edit provenance)"))
        blocks.append(RationaleBlock(provenance="Analyst-edited", text=u.get("recommendation_rationale"),
                                     author=u.get("edited_by"), at=u.get("edited_at")))
    else:
        blocks.append(RationaleBlock(provenance="AI-drafted", text=u.get("recommendation_rationale")))
    if u.get("analyst_notes"):
        blocks.append(RationaleBlock(provenance="Analyst notes", text=u.get("analyst_notes"),
                                     author=u.get("edited_by"), at=u.get("edited_at")))
    notes = (b.worksheet or {}).get("reviewer_notes")
    if notes:
        blocks.append(RationaleBlock(provenance="Reviewer notes", text=notes,
                                     author=(b.worksheet or {}).get("reviewer_id")))
    evidence: list[str] = []
    for h in u.get("hypotheses") or []:
        evidence += [str(e) for e in (h.get("evidence_ids") or []) if str(e) not in evidence]
    return RationaleField(blocks=blocks, citations=[str(x) for x in u.get("regulatory_citations") or []],
                          verification_status=u.get("verification_status"), key_evidence_ids=evidence)


def _investigator(b: ThreadBundle, c: dict[str, Any]) -> InvestigatorField:
    started = next((str(r["actor"]) for r in b.audit if r["event_type"] == "investigation_requested"), None)
    source: Literal["reassignment", "investigation_requested", "unassigned"]
    if b.assignments:
        owner, source = str(b.assignments[-1]["assignee"]), "reassignment"
    elif started:
        owner, source = started, "investigation_requested"
    else:
        owner, source = None, "unassigned"
    approver = (b.case or {}).get("approver_id") or ((b.worksheet or {}).get("reviewer_id") if c["rejected"] else None)
    editor = (c["usable"] or {}).get("edited_by")
    warnings = []
    for who, label in ((owner, "investigator"), (started, "requester"), (editor, "last editor")):
        if approver and who and who == approver:
            warnings.append(f"four-eyes violation: the approver ({approver}) is also the {label}")
    return InvestigatorField(investigator=owner, source=source,
                             display=owner or "Unassigned (pre-dates assignment tracking)", started_by=started,
                             approver=approver, editor=editor, four_eyes_warnings=sorted(set(warnings)),
                             reassignments=len(b.assignments))


def _resolution(b: ThreadBundle, c: dict[str, Any]) -> ResolutionField:
    if b.case is not None:
        at = str(b.case["committed_at"])
        return ResolutionField(status="resolved", label="Resolved (case committed)", at_utc=at, at_local=local_time(at))
    if c["rejected"]:
        row = next((r for r in reversed(b.audit) if r["event_type"] == "disposition_rejected_by_human"), None)
        at = str(row["created_at"]) if row else str((b.worksheet or {}).get("updated_at") or "")
        return ResolutionField(status="rejected", label="Rejection timestamp (worksheet returned; no case)",
                               at_utc=at or None, at_local=local_time(at))
    return ResolutionField(status="not_resolved", label="Not resolved")


def _timeline_note(passage_id: Optional[str]) -> Optional[str]:
    if not passage_id:
        return None
    rec = corpus_passage(passage_id)
    if rec is None:
        return f"{passage_id} is not in the corpus: elapsed days only, no deadline stated"
    verified = "human-verified" if rec.get("human_verified") else "NOT yet human-verified"
    return f"filing timeline: {passage_id} ({rec.get('clause_number', '')}; {verified})"


def _str_and_category(b: ThreadBundle, human: Optional[str], now: datetime) -> tuple[StrFilingField,
                                                                                   RegulatoryCategoryField]:
    rep = get_policy().reporting
    latest = b.filings[-1] if b.filings else None
    hist = len(b.filings)
    cat_code = latest.get("regulatory_category") if latest else None
    category = RegulatoryCategoryField(code=cat_code, description=rep.regulatory_categories.get(cat_code or ""),
                                       required=bool(latest and latest["filed"] == "Y"),
                                       display=cat_code or "Not recorded",
                                       reason=latest.get("category_reason") if latest else None)
    if b.case is None:
        return StrFilingField(status="awaiting_case", applicable=False, history_count=hist,
                              display="Not applicable until a case is committed"), category
    committed = parse_iso(str(b.case["committed_at"]))
    days = (now - committed).days if committed else None
    common: dict[str, Any] = {"history_count": hist, "days_since_commit": days}
    if latest is not None:
        common.update(filed=latest["filed"], filing_reference=latest.get("filing_reference"),
                      filed_on=latest.get("filed_on"), not_filed_reason=latest.get("not_filed_reason"),
                      recorded_by=latest.get("recorded_by"), recorded_at=latest.get("recorded_at"))
    if human != "escalate_str":
        shown = "Not applicable" + (" (recorded: not filed)" if latest and latest["filed"] == "N" else "")
        return StrFilingField(status="not_applicable", applicable=False, display=shown, **common), category
    if latest is None:
        return StrFilingField(status="pending", applicable=True, display=f"STR decision pending ({days} days)",
                              timeline_passage=rep.str_timeline_passage,
                              timeline_passage_note=_timeline_note(rep.str_timeline_passage), **common), category
    if latest["filed"] == "Y":
        shown = f"Y - {latest.get('filing_reference')} (filed {latest.get('filed_on')})"
        return StrFilingField(status="filed", applicable=True, display=shown, **common), category
    return StrFilingField(status="not_filed", applicable=True,
                          display=f"N - {latest.get('not_filed_reason')}", **common), category


def _status(b: ThreadBundle, human: Optional[str], str_field: StrFilingField) -> ReportStatus:
    if human is None:
        return ReportStatus.DRAFT
    if b.case is None or str_field.status == "pending":
        return ReportStatus.DECIDED
    return ReportStatus.FINAL


def _text_flags(rationale: RationaleField, str_field: StrFilingField, b: ThreadBundle) -> list[TextFlag]:
    texts = [(f"rationale.{blk.provenance}", blk.text) for blk in rationale.blocks]
    texts.append(("str_filing.not_filed_reason", str_field.not_filed_reason))
    texts += [(f"assignment.{a['assignment_id']}.reason", a.get("reason")) for a in b.assignments]
    return [TextFlag(field=name, check=check, match=match)
            for name, text in texts for check, match in screen_text(text)]


def _appendix(c: dict[str, Any]) -> AppendixField:
    fs = c["state"].get("flow_summary") if isinstance(c["state"].get("flow_summary"), dict) else {}
    paths = (c["usable"] or {}).get("candidate_paths") or []

    def s(v: Any) -> Optional[str]:
        return None if v is None else str(v)

    rows = [FlowPathRow(path_id=str(p.get("path_id", "")), chain=" -> ".join(str(n) for n in p.get("nodes") or []),
                        hop_count=str(p.get("hop_count", "")), outflow_inr=str(p.get("total_outflow_inr", "")),
                        consolidated_inr=str(p.get("total_consolidated_inr", "")),
                        retention_pct=str(p.get("retention_pct", "")))
            for p in paths if isinstance(p, dict)]
    return AppendixField(total_outflow_inr=s(fs.get("total_outflow_inr")),
                         total_consolidated_inr=s(fs.get("total_consolidated_inr")),
                         consolidated_pct=s(fs.get("consolidated_pct")),
                         total_retained_inr=s(fs.get("total_retained_inr")),
                         retained_pct=s(fs.get("retained_pct")), paths=rows)


def report_hash(report: DispositionReport) -> str:
    return canonical_sha256(report.model_dump(mode="json", exclude={"generated_at", "report_hash"}))


def build_from_bundle(b: ThreadBundle, now: Optional[datetime] = None) -> DispositionReport:
    now = now or datetime.now(timezone.utc)
    c = _ctx(b)
    disposition = _disposition(b, c)
    rationale = _rationale(b, c)
    str_field, category = _str_and_category(b, c["human"], now)
    usable = c["usable"] or {}
    notes = AuditNotesField(
        timeline=audit_trail.timeline(b, now),
        overrides=audit_trail.overrides(disposition.ai_recommendation, disposition.final_recommendation,
                                        c["human"], usable.get("edited_by")),
        integrity=audit_trail.integrity(b, c["content"]),
        degraded_evidence=[str(x) for x in usable.get("degraded_evidence") or []],
        missing_evidence=[str(x) for x in usable.get("missing_evidence") or []],
        tool_error_count=int(c["state"].get("tool_error_count") or 0),
        redacted=bool(c["redacted"]),
    )
    report = DispositionReport(
        status=_status(b, c["human"], str_field), generated_at=now.isoformat(), alert_id=_alert_id(b),
        alert_type=_alert_type(b, c), risk_score=_risk(c), disposition=disposition, rationale=rationale,
        investigator=_investigator(b, c), resolution=_resolution(b, c), str_filing=str_field,
        regulatory_category=category, audit_notes=notes, text_flags=_text_flags(rationale, str_field, b),
        appendix=_appendix(c),
    )
    return report.model_copy(update={"report_hash": report_hash(report)})


def build_disposition_report(thread_id: str, now: Optional[datetime] = None) -> DispositionReport:
    """The disposition report for one investigation thread (read-only; raises ReportNotFound)."""
    bundle = load_bundle(thread_id)
    if bundle is None:
        raise ReportNotFound(thread_id)
    return build_from_bundle(bundle, now)
