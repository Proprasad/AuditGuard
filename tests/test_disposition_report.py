"""
Disposition report builder and renderers (Prompt 20; docs/audit/DISPOSITION_REPORT_PLAN.md).

Every investigation here is a SYNTHETIC fixture on the per-test isolated DB (tests/reporting_fixtures.py).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import logging
from typing import Any

import pytest

from src.core.canonical import dumps_json
from src.db import report_repo
from src.db.database import get_db, init_db, reset_db_init
from src.models import DispositionWorksheet
from src.reporting import records
from src.reporting.builder import build_disposition_report
from src.reporting.mappings import normalise_disposition, report_outcome
from src.reporting.models import DispositionReport
from src.reporting.register import build_register, register_row, safe_cell, to_csv
from src.reporting.render_html import render_report_html
from tests import reporting_fixtures as fx

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)



def _today() -> date:
    return datetime.now(timezone.utc).date()


def _report(f: dict[str, Any], now: datetime = NOW) -> DispositionReport:
    return build_disposition_report(f["thread_id"], now)


def _filing(f: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return records.record_str_filing(f["case_id"], records.StrFilingRequest(**kw), "reviewer")


# ------------------------------------------------------------------------------------------------ fields and states


def test_no_worksheet_yet_is_a_draft_not_yet_scored() -> None:
    r = _report(fx.make_thread(with_worksheet=False))
    assert r.status.value == "DRAFT" and r.disposition.draft_banner == "DRAFT - not a decision"
    assert r.risk_score.status == "not_yet_scored" and r.risk_score.assessment_label == "Not yet scored"
    assert r.audit_notes.integrity.status == "no_worksheet"
    assert r.resolution.label == "Not resolved" and r.str_filing.status == "awaiting_case"


def test_pending_worksheet_shows_ai_recommendation_and_both_risk_values() -> None:
    r = _report(fx.make_thread())
    assert r.status.value == "DRAFT"
    d = r.disposition
    assert (d.ai_recommendation, d.final_recommendation, d.human_decision) == ("escalate_str", "escalate_str", None)
    assert d.outcome == "Open - awaiting human review" and not d.is_final_decision
    assert r.risk_score.alert_risk_level == "HIGH" and "intake" in r.risk_score.alert_risk_note
    assert r.risk_score.assessment_score_pct == "72.0"
    assert r.risk_score.assessment_label.startswith("the model's assessment score for the recommended disposition")
    assert "calibrated" not in r.risk_score.assessment_label.replace("not calibrated", "")
    assert r.investigator.display == "analyst" and r.investigator.source == "investigation_requested"
    assert r.rationale.citations == ["PMLR-2005-R8-P02"] and "TXN-FIX-001" in r.rationale.key_evidence_ids
    assert r.audit_notes.integrity.display == "✅ match"
    assert r.audit_notes.missing_evidence and r.audit_notes.degraded_evidence and r.audit_notes.tool_error_count == 1
    assert r.alert_id.mode == "c1_single" and r.alert_id.worksheet_id


def test_analyst_edit_that_changes_the_disposition_is_an_override_with_provenance() -> None:
    f = fx.make_thread(rationale="Original AI rationale (synthetic).")
    fx.edit(f, disposition="request_info", rationale="Analyst rationale (synthetic).")
    r = _report(f)
    assert (r.disposition.ai_recommendation, r.disposition.final_recommendation) == ("escalate_str", "request_info")
    kinds = [o.kind for o in r.audit_notes.overrides]
    assert kinds == ["analyst_changed_disposition"]
    blocks = {b.provenance: b for b in r.rationale.blocks}
    assert blocks["AI-drafted"].text == "Original AI rationale (synthetic)."
    edited = blocks["Analyst-edited"]
    assert edited.text == "Analyst rationale (synthetic)." and edited.author == "admin"
    edit_ev = next(e for e in r.audit_notes.timeline if e.event.startswith("Analyst edit"))
    assert "escalate_str -> request_info" in edit_ev.detail and "recommended_disposition" in edit_ev.detail


def test_edit_that_predates_provenance_says_the_original_was_not_recorded() -> None:
    f = fx.make_thread()
    fx.edit(f, rationale="Edited (synthetic).")
    with get_db() as conn:  # an edit row as written before edit provenance existed: hashes only
        conn.execute("UPDATE audit_logs SET details_json = ? WHERE event_type = 'worksheet_edited_hash_invalidated'",
                     (json.dumps({"worksheet_id": f["worksheet_id"], "previous_hash": "a", "new_hash": "b"}),))
    ai = next(b for b in _report(f).rationale.blocks if b.provenance == "AI-drafted")
    assert ai.text is None and "not recorded" in str(ai.note)


def test_reviewer_rejection_is_returned_with_its_timestamp() -> None:
    f = fx.make_thread()
    fx.reject(f)
    r = _report(f)
    assert r.disposition.human_decision == "rejected"
    assert r.disposition.outcome == "Returned - reviewer rejected the worksheet"
    assert r.status.value == "DECIDED" and r.resolution.status == "rejected" and r.resolution.at_utc
    assert "reviewer_rejected" in [o.kind for o in r.audit_notes.overrides]
    assert any(b.provenance == "Reviewer notes" for b in r.rationale.blocks)


def test_committed_close_benign_is_final_and_str_not_applicable() -> None:
    f = fx.make_thread(disposition="close_benign")
    fx.commit(f)
    r = _report(f)
    assert r.status.value == "FINAL" and r.disposition.outcome == "Closed - no suspicion"
    assert r.str_filing.status == "not_applicable" and r.str_filing.display == "Not applicable"
    assert r.resolution.status == "resolved" and str(r.resolution.at_local).endswith("IST")
    assert r.alert_id.case_id and r.investigator.approver == "reviewer" and not r.investigator.four_eyes_warnings
    assert any(e.event == "Case committed" for e in r.audit_notes.timeline)
    assert any(e.event == "Approval token consumed" for e in r.audit_notes.timeline)


def test_committed_escalation_without_filing_is_decided_and_str_pending() -> None:
    f = fx.make_thread()
    fx.commit(f)
    r = _report(f, NOW + timedelta(days=30))
    assert r.status.value == "DECIDED" and r.str_filing.status == "pending"
    assert r.str_filing.days_since_commit is not None and r.str_filing.days_since_commit >= 29
    assert r.str_filing.display.startswith("STR decision pending (")
    assert r.str_filing.timeline_passage == "PMLR-2005-R8-P02"
    assert "PMLR-2005-R8-P02" in str(r.str_filing.timeline_passage_note)


def test_filing_y_with_reference_makes_the_report_final() -> None:
    f = fx.make_thread()
    fx.commit(f)
    _filing(f, filed="Y", filing_reference=" FIU-SYNTH-0001 ", filed_on=_today(), regulatory_category="STR")
    r = _report(f)
    assert r.status.value == "FINAL" and r.str_filing.status == "filed"
    assert r.str_filing.filing_reference == "FIU-SYNTH-0001"  # trimmed
    assert r.regulatory_category.code == "STR" and r.regulatory_category.required


def test_filing_n_with_a_reason() -> None:
    f = fx.make_thread()
    fx.commit(f)
    _filing(f, filed="N", not_filed_reason="Synthetic: Principal Officer decided not to file.")
    r = _report(f)
    assert r.status.value == "FINAL" and r.str_filing.status == "not_filed"
    assert r.str_filing.display.startswith("N - Synthetic")


@pytest.mark.parametrize(("legacy", "internal"), [
    ("ESCALATE_STR_REVIEW", "escalate_str"), ("CLOSE_BENIGN", "close_benign"),
    ("INSUFFICIENT_DATA", "request_info"), ("REJECTED", "rejected"),
])
def test_legacy_uppercase_dispositions_map(legacy: str, internal: str) -> None:
    assert normalise_disposition(legacy) == internal and report_outcome(legacy)[0] == internal


def test_legacy_value_in_a_stored_case_maps() -> None:
    f = fx.make_thread()
    fx.commit(f)
    with get_db() as conn:
        conn.execute("UPDATE cases SET disposition = 'ESCALATE_STR_REVIEW' WHERE case_id = ?", (f["case_id"],))
    r = _report(f)
    assert r.disposition.human_decision == "escalate_str" and r.disposition.outcome == "Escalated - STR review"


def test_outcome_of_no_decision_is_open() -> None:
    assert report_outcome(None) == ("pending", "Open - awaiting human review")


def test_unmapped_rule_reports_other_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    f = fx.make_thread(rule="SYNTHETIC_UNMAPPED_RULE")
    with caplog.at_level(logging.WARNING, logger="auditguard.reporting"):
        r = _report(f)
    assert r.alert_type.category.value == "OTHER" and not r.alert_type.mapped
    assert r.alert_type.label == "Other - SYNTHETIC_UNMAPPED_RULE"
    assert "SYNTHETIC_UNMAPPED_RULE" in caplog.text


def test_mapped_rule_shows_category_and_typology() -> None:
    r = _report(fx.make_thread())
    assert r.alert_type.category.value == "TRANSACTION_MONITORING" and r.alert_type.mapped
    assert r.alert_type.label.startswith("Transaction Monitoring - scatter-gather")


def test_sanctions_flag_in_the_network_is_a_secondary_flag_not_the_alert_type() -> None:
    f = fx.make_thread()
    with get_db() as conn:  # synthetic: mark the root customer as a sanctions hit in the isolated DB
        conn.execute("UPDATE customers SET sanctions_flag = 1 WHERE customer_id = "
                     "(SELECT customer_id FROM accounts WHERE account_id = ?)", (f["root"],))
    r = _report(f)
    assert r.alert_type.category.value == "TRANSACTION_MONITORING"
    assert {(s.account_id, s.flag) for s in r.alert_type.screening_flags} >= {(f["root"], "sanctions")}


# ------------------------------------------------------------------------------------------------ integrity, four-eyes


@pytest.mark.parametrize("tamper", ["value", "extra_key"])
def test_tampered_content_shows_mismatch(tamper: str) -> None:
    f = fx.make_thread()
    content = dict(f["content"])
    if tamper == "value":
        content["recommendation_rationale"] = "tampered"
    else:
        content["injected"] = "tampered"
    with get_db() as conn:
        conn.execute("UPDATE worksheets SET content_json = ? WHERE worksheet_id = ?",
                     (dumps_json(content), f["worksheet_id"]))
    integ = _report(f).audit_notes.integrity
    assert integ.status == "mismatch" and integ.display == "❌ MISMATCH"


def test_case_hash_mismatch_is_shown() -> None:
    f = fx.make_thread(disposition="close_benign")
    fx.commit(f)
    with get_db() as conn:
        conn.execute("UPDATE cases SET payload_hash = 'f00d' WHERE case_id = ?", (f["case_id"],))
    assert _report(f).audit_notes.integrity.status == "mismatch"


def test_same_person_investigates_and_approves_shows_a_warning() -> None:
    from src.api.users import ensure_seed_users
    import os

    ensure_seed_users(os.environ)
    f = fx.make_thread(disposition="close_benign")
    records.reassign(f["thread_id"], records.AssignmentRequest(assignee="reviewer", reason="synthetic"), "admin")
    fx.commit(f, reviewer="reviewer")  # the commit check bars the requester and editor, not a reassigned owner
    inv = _report(f).investigator
    assert inv.investigator == "reviewer" and inv.source == "reassignment"
    assert inv.four_eyes_warnings == ["four-eyes violation: the approver (reviewer) is also the investigator"]


def test_thread_without_a_recorded_starter_is_unassigned() -> None:
    r = _report(fx.make_thread(requester=None))
    assert r.investigator.display == "Unassigned (pre-dates assignment tracking)"


# ------------------------------------------------------------------------------------------------ audit of writes


def test_assignment_and_filing_writes_are_audited_and_corrections_append() -> None:
    from src.api.users import ensure_seed_users
    import os

    ensure_seed_users(os.environ)
    f = fx.make_thread()
    records.reassign(f["thread_id"], records.AssignmentRequest(assignee="reviewer", reason="leave cover"), "admin")
    fx.commit(f, reviewer="admin")
    _filing(f, filed="N", not_filed_reason="Synthetic first entry.")
    _filing(f, filed="Y", filing_reference="FIU-SYNTH-2", filed_on=_today(), regulatory_category="STR")
    with get_db() as conn:
        events = [r[0] for r in conn.execute("SELECT event_type FROM audit_logs WHERE thread_id = ? ORDER BY log_id",
                                             (f["thread_id"],)).fetchall()]
        filings = conn.execute("SELECT filing_id, filed, supersedes_filing_id FROM str_filings WHERE case_id = ? "
                               "ORDER BY filing_id", (f["case_id"],)).fetchall()
    assert report_repo.ASSIGNMENT_EVENT in events
    assert events.count(report_repo.FILING_EVENT) == 1 and events.count(report_repo.FILING_CORRECTION_EVENT) == 1
    assert [r[1] for r in filings] == ["N", "Y"] and filings[1][2] == filings[0][0], "the correction appends"
    r = _report(f)
    assert r.str_filing.filed == "Y" and r.str_filing.history_count == 2


@pytest.mark.parametrize(("disposition", "kw", "code"), [
    ("escalate_str", {"filed": "Y", "regulatory_category": "STR"}, "FILING_DETAILS_REQUIRED"),
    ("close_benign", {"filed": "Y", "filing_reference": "R1", "filed_on": "today", "regulatory_category": "STR"},
     "FILING_NOT_APPLICABLE"),
    ("escalate_str", {"filed": "N"}, "NOT_FILED_REASON_REQUIRED"),
    ("escalate_str", {"filed": "Y", "filing_reference": "R1", "filed_on": "today"}, "REGULATORY_CATEGORY_REQUIRED"),
    ("escalate_str", {"filed": "Y", "filing_reference": "R1", "filed_on": "today", "regulatory_category": "CTR"},
     "CATEGORY_REASON_REQUIRED"),
    ("escalate_str", {"filed": "Y", "filing_reference": "R1", "filed_on": "today", "regulatory_category": "XYZ"},
     "UNKNOWN_REGULATORY_CATEGORY"),
    ("escalate_str", {"filed": "Y", "filing_reference": "R" * 65, "filed_on": "today", "regulatory_category": "STR"},
     "FILING_REFERENCE_TOO_LONG"),
    ("escalate_str", {"filed": "N", "not_filed_reason": "We will tell the customer that an STR was filed."},
     "TEXT_SCREENING_FAILED"),
])
def test_filing_rules_are_enforced(disposition: str, kw: dict[str, Any], code: str) -> None:
    f = fx.make_thread(disposition=disposition)
    fx.commit(f)
    if kw.get("filed_on") == "today":
        kw["filed_on"] = _today()
    with pytest.raises(records.RecordError) as err:
        _filing(f, **kw)
    assert err.value.code == code and err.value.status_code == 422


def test_filing_needs_a_committed_case() -> None:
    with pytest.raises(records.RecordError) as err:
        records.record_str_filing("CASE-DISP-NOPE", records.StrFilingRequest(filed="N"), "reviewer")
    assert err.value.status_code == 404


# ------------------------------------------------------------------------------------------------ renderers


def test_html_escapes_stored_text() -> None:
    f = fx.make_thread(disposition="close_benign", rationale="<script>alert('r')</script> synthetic")
    fx.commit(f, notes="<script>alert('n')</script>")
    page = render_report_html(_report(f))
    assert "<script>alert(" not in page and "&lt;script&gt;alert(" in page
    assert "CONFIDENTIAL - internal compliance record" in page and _report(f).report_hash in page
    for i in range(1, 11):
        assert f"<h2>{i}. " in page


def test_free_text_that_fails_screening_is_flagged_not_dropped() -> None:
    f = fx.make_thread(disposition="close_benign")
    fx.commit(f, notes="Please inform the customer about the STR filing.")
    r = _report(f)
    assert any(t.check == "tipping_off" and t.field == "rationale.Reviewer notes" for t in r.text_flags)
    assert any(b.text == "Please inform the customer about the STR filing." for b in r.rationale.blocks)
    assert "Free-text screening flagged" in render_report_html(r)


def test_csv_guards_against_formula_injection() -> None:
    assert [safe_cell(v) for v in ("=1+1", "+x", "-x", "@x", "ok")] == ["'=1+1", "'+x", "'-x", "'@x", "ok"]
    f = fx.make_thread(rationale="=HYPERLINK(\"http://x\") synthetic")
    text = to_csv([register_row(_report(f))])
    assert "'=HYPERLINK" in text and text.splitlines()[0].startswith("alert_id,thread_id")


def test_json_round_trips_and_register_has_one_row_per_thread() -> None:
    a, b = fx.make_thread(), fx.make_thread(with_worksheet=False)
    r = _report(a)
    assert DispositionReport.model_validate_json(r.model_dump_json()) == r
    with get_db() as conn:
        threads = conn.execute("SELECT COUNT(*) FROM thread_checkpoints").fetchone()[0]
    rows = build_register(now=NOW)
    assert len(rows) == threads and {a["thread_id"], b["thread_id"]} <= {x.alert_id.thread_id for x in rows}
    assert [x.alert_id.thread_id for x in build_register(status="DRAFT", now=NOW)]


def test_report_hash_is_stable_and_ignores_generation_time() -> None:
    f = fx.make_thread()
    r1, r2 = _report(f, NOW), _report(f, NOW + timedelta(hours=1))
    assert r1.report_hash == r2.report_hash and len(r1.report_hash) == 64 and r1.generated_at != r2.generated_at


# ------------------------------------------------------------------------------------------------ erasure, migration


def test_erased_customer_is_redacted_in_the_report() -> None:
    from src.api.services.erasure import erase_customer

    f = fx.make_thread(rationale="Synthetic rationale naming the root account.")
    with get_db() as conn:
        cust = conn.execute("SELECT customer_id FROM accounts WHERE account_id = ?", (f["root"],)).fetchone()[0]
    erase_customer(str(cust), "admin")
    r = _report(f)
    assert r.audit_notes.redacted and r.audit_notes.integrity.status == "redacted"
    assert r.rationale.blocks[0].text == "[REDACTED: right to erasure]"
    assert "Synthetic rationale" not in r.model_dump_json()
    assert any(e.event == "Erasure applied" for e in r.audit_notes.timeline)


def test_existing_db_without_the_new_tables_upgrades_and_renders() -> None:
    f = fx.make_thread()
    with get_db() as conn:
        conn.execute("DROP TABLE investigation_assignments")
        conn.execute("DROP TABLE str_filings")
    reset_db_init()
    init_db()
    assert _report(f).status.value == "DRAFT"


# ------------------------------------------------------------------------------------------------ guards


def test_building_a_report_makes_no_llm_or_network_call(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from src.llm.client import LLMClient

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the report generator must not call an LLM or the network")

    monkeypatch.setattr(LLMClient, "chat", boom)
    monkeypatch.setattr(httpx.Client, "send", boom)
    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    f = fx.make_thread()
    assert render_report_html(_report(f))


def test_canonical_worksheet_hash_is_unchanged() -> None:
    content = fx.worksheet_content("ALT-FIXTURE-0001", "escalate_str", "Pinned synthetic rationale.")
    ws = DispositionWorksheet.model_validate({**content, "investigator_agent": "x"})
    assert ws.compute_hash() == "7a270b425222a244e947bdca052fed6d06f631260e227394c81bafb2eacdb14d"
