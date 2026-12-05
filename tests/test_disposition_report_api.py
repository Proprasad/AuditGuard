"""
Disposition report API and CLI (Prompt 20): RBAC, validation, identity from the JWT, register JSON / CSV and export.
All investigations are SYNTHETIC fixtures on the per-test isolated DB.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timezone
import io
import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from src.cli import app as cli_app
from src.reporting.models import DispositionReport
from tests import reporting_fixtures as fx



def _today() -> date:
    return datetime.now(timezone.utc).date()


def _committed(disposition: str = "escalate_str") -> dict[str, Any]:
    f = fx.make_thread(disposition=disposition)
    fx.commit(f, reviewer="admin")  # the seeded analyst requested it, so a different user approves
    return f


def test_report_json_html_and_old_export_link(client: Any, auth: Any) -> None:
    f = fx.make_thread()
    h = auth("analyst")
    r = client.get(f"/api/v1/investigations/{f['thread_id']}/report", headers=h)
    assert r.status_code == 200
    report = DispositionReport.model_validate(r.json())
    assert report.alert_id.thread_id == f["thread_id"] and report.status.value == "DRAFT"
    for path in ("report.html", "export"):
        page = client.get(f"/api/v1/investigations/{f['thread_id']}/{path}", headers=h)
        assert page.status_code == 200 and "AML Investigation Disposition Report" in page.text
        assert "CONFIDENTIAL - internal compliance record" in page.text and report.report_hash in page.text
    assert client.get("/api/v1/investigations/thr-nope/report", headers=h).status_code == 404
    assert client.get(f"/api/v1/investigations/{f['thread_id']}/report").status_code == 401


def test_analyst_cannot_reassign_or_record_a_filing(client: Any, auth: Any) -> None:
    f = _committed()
    h = auth("analyst")
    assert client.post(f"/api/v1/investigations/{f['thread_id']}/assignment", headers=h,
                       json={"assignee": "reviewer"}).status_code == 403
    assert client.post(f"/api/v1/cases/{f['case_id']}/str-filing", headers=h,
                       json={"filed": "N", "not_filed_reason": "synthetic"}).status_code == 403


def test_reviewer_reassigns_and_identity_comes_from_the_jwt(client: Any, auth: Any) -> None:
    f = fx.make_thread()
    h = auth("senior_reviewer")
    spoof = client.post(f"/api/v1/investigations/{f['thread_id']}/assignment", headers=h,
                        json={"assignee": "admin", "assigned_by": "mallory"})
    assert spoof.status_code == 422, "identity fields in the body are refused, never used"
    ok = client.post(f"/api/v1/investigations/{f['thread_id']}/assignment", headers=h,
                     json={"assignee": "admin", "reason": "synthetic cover"})
    assert ok.status_code == 200 and ok.json()["assigned_by"] == "reviewer"
    assert client.post(f"/api/v1/investigations/{f['thread_id']}/assignment", headers=h,
                       json={"assignee": "nobody-such"}).json()["detail"]["code"] == "UNKNOWN_ASSIGNEE"
    rep = client.get(f"/api/v1/investigations/{f['thread_id']}/report", headers=h).json()
    assert rep["investigator"]["investigator"] == "admin" and rep["investigator"]["source"] == "reassignment"


def test_filing_validation_over_the_api(client: Any, auth: Any) -> None:
    h = auth("senior_reviewer")
    esc, benign = _committed(), _committed_other()
    no_ref = client.post(f"/api/v1/cases/{esc['case_id']}/str-filing", headers=h,
                         json={"filed": "Y", "regulatory_category": "STR"})
    assert no_ref.status_code == 422 and no_ref.json()["detail"]["code"] == "FILING_DETAILS_REQUIRED"
    on_benign = client.post(f"/api/v1/cases/{benign['case_id']}/str-filing", headers=h,
                            json={"filed": "Y", "filing_reference": "R", "filed_on": str(_today()),
                                  "regulatory_category": "STR"})
    assert on_benign.status_code == 422 and on_benign.json()["detail"]["code"] == "FILING_NOT_APPLICABLE"
    spoof = client.post(f"/api/v1/cases/{esc['case_id']}/str-filing", headers=h,
                        json={"filed": "N", "not_filed_reason": "synthetic", "recorded_by": "mallory"})
    assert spoof.status_code == 422
    ok = client.post(f"/api/v1/cases/{esc['case_id']}/str-filing", headers=h,
                     json={"filed": "Y", "filing_reference": "FIU-SYNTH-9", "filed_on": str(_today()),
                           "regulatory_category": "STR"})
    assert ok.status_code == 200 and ok.json()["recorded_by"] == "reviewer"
    assert client.post("/api/v1/cases/CASE-NOPE/str-filing", headers=h, json={"filed": "N"}).status_code == 404
    rep = client.get(f"/api/v1/investigations/{esc['thread_id']}/report", headers=h).json()
    assert rep["status"] == "FINAL" and rep["str_filing"]["filing_reference"] == "FIU-SYNTH-9"


def _committed_other() -> dict[str, Any]:
    f = fx.make_thread(disposition="close_benign", alert_offset=1)  # cases are unique per alert
    fx.commit(f, reviewer="admin")
    return f


def test_register_json_and_csv(client: Any, auth: Any) -> None:
    fx.make_thread()
    fx.make_thread(with_worksheet=False)
    h = auth("analyst")
    data = client.get("/api/v1/reports?limit=500", headers=h).json()
    assert data["total"] == len(data["items"]) >= 2
    drafts = client.get("/api/v1/reports?status=DRAFT&category=TRANSACTION_MONITORING", headers=h).json()
    assert drafts["total"] >= 2 and all(i["report_status"] == "DRAFT" for i in drafts["items"])
    assert client.get("/api/v1/reports?from=2099-01-01", headers=h).json()["total"] == 0
    resp = client.get("/api/v1/reports?format=csv", headers=h)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert len(rows) == data["total"] and "integrity" in rows[0]
    assert client.get("/api/v1/reports?status=BOGUS", headers=h).status_code == 422


def test_cli_exports_reports_register_and_manifest(tmp_path: Path) -> None:
    f = fx.make_thread()
    out = tmp_path / "reports"
    res = CliRunner().invoke(cli_app, ["reports", "export", "--all", "--format", "html", "--out", str(out)])
    assert res.exit_code == 0, res.output
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["count"] == len(manifest["reports"]) >= 1
    assert (out / f"{f['thread_id']}.html").exists() and (out / "register.csv").exists()
    one = CliRunner().invoke(cli_app, ["reports", "export", "--thread", f["thread_id"], "--format", "json",
                                       "--out", str(out / "one")])
    assert one.exit_code == 0 and (out / "one" / f"{f['thread_id']}.json").exists()
    assert CliRunner().invoke(cli_app, ["reports", "export", "--out", str(out)]).exit_code == 2
