"""
Frontend Workbench DOM-Contract, ES-Module Asset & Live SSE Integration Tests
Verifies:
  1. Every `document.getElementById('...')` in `app.js` exists in `index.html` (save dynamic modal/subview IDs).
  2. All 9 sidebar `data-nav` items and all 5 center `data-tab` buttons exist in `index.html`.
  3. Live SSE stream (`/api/v1/investigations/{thread_id}/stream`) emits `started`, `plan_updated`,
     `agent_updated`, `tool_called`, `verification_completed`, and `interrupt_required` with full
     `flow_summary`, `workflow_steps`, `agent_runs`, `transactions`, and `worksheet`.
"""

import json
import re
from pathlib import Path

STATIC_DIR = Path("src/ui/static")
DYNAMIC_IDS = {
    "regSearchInput",
    "btnRegSearch",
    "regResultsTable",
    "btnToggleLlm",
    "llmFastModelSelect",
    "llmStrongModelSelect",
    "btnSaveModels",
    "btnPingLlm",
    "llmTestStatus",
}


def test_every_static_dom_id_in_app_js_exists_in_index_html():
    html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")

    html_ids = set(re.findall(r'id="([^"]+)"', html_text))
    referenced_ids = set(re.findall(r'getElementById\("([^"]+)"\)', app_js))

    missing = referenced_ids - html_ids - DYNAMIC_IDS
    assert not missing, f"DOM IDs referenced in app.js missing from index.html: {missing}"
    assert "switchNav(" not in app_js, "app.js must call switchSidebarView(), not undefined switchNav()"


def test_all_10_sidebar_navs_and_5_center_tabs_present():
    html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    navs = set(re.findall(r'data-nav="([^"]+)"', html_text))
    tabs = set(re.findall(r'data-tab="([^"]+)"', html_text))

    assert navs == {
        "investigation",
        "alerts",
        "cases",
        "customers",
        "graph_explorer",
        "regulations",
        "reports",
        "audit",
        "analytics",
        "settings",
    }
    assert tabs == {"graph", "flow", "hypotheses", "evidence", "agents"}


def test_sse_stream_emits_complete_workbench_telemetry(client, auth):
    headers = auth("analyst")
    reg = client.post(
        "/api/v1/investigations",
        json={"alert_id": "ALT-2026-0412", "mode": "c2_multi"},
        headers=headers,
    ).json()
    tid = reg["thread_id"]

    events = []
    interrupt_payload = None
    with client.stream("GET", f"/api/v1/investigations/{tid}/stream", headers=headers) as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line.startswith("event: "):
                events.append(line.split("event: ", 1)[1].strip())
            elif line.startswith("data: "):
                d = json.loads(line.split("data: ", 1)[1])
                if d.get("event") == "interrupt_required":
                    interrupt_payload = d

    assert "started" in events
    assert "plan_updated" in events
    assert "agent_updated" in events
    assert "tool_called" in events
    assert "replan_triggered" in events
    assert "verification_completed" in events
    assert "interrupt_required" in events

    assert interrupt_payload is not None
    # AG2-28: the durable, broadcast terminal event carries no state dump; the full state comes from /state.
    assert "state" not in interrupt_payload and "worksheet" not in interrupt_payload
    assert interrupt_payload["state_url"] == f"/api/v1/investigations/{tid}/state"
    st = client.get(interrupt_payload["state_url"], headers=headers).json()["state"]
    assert st["flow_summary"]["total_outflow_inr"] == "900000.00"
    assert st["flow_summary"]["total_consolidated_inr"] == "828000.00"
    assert st["flow_summary"]["total_retained_inr"] == "72000.00"
    assert len(st["transactions"]) == 6
    assert len(st["workflow_steps"]) == 7
    assert len(st["agent_runs"]) == 4


def test_llm_config_toggle_and_secret_masking(client, auth):
    admin = auth("admin")
    assert client.post("/api/v1/config/llm", json={"enabled": False}, headers=auth("analyst")).status_code == 403
    assert client.post("/api/v1/config/llm", json={"model": "gpt\ninjected"}, headers=admin).status_code == 422
    r1 = client.post("/api/v1/config/llm", json={"enabled": False, "model": "openai/gpt-5-mini"}, headers=admin)
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["c1_and_specialist_model"] == "openai/gpt-5-mini"
    # Full API secret must never appear in API payload
    assert len(data1["key_preview"]) <= 20

    r2 = client.post("/api/v1/config/llm", json={"enabled": False, "strong_model": "openai/gpt-5-nano"}, headers=admin)
    assert r2.status_code == 200
    assert r2.json()["c2_supervisor_model"] == "openai/gpt-5-nano"


def test_case_switch_resets_workspace_and_guards_stale_streams():
    app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
    api_js = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
    graph_js = (STATIC_DIR / "js" / "graph-view.js").read_text(encoding="utf-8")

    # Switching cases must abort prior SSE stream, reset in-memory state/DOM, and guard against out-of-order streams
    assert "function resetInvestigationWorkspace()" in app_js
    assert "api.closeStream()" in app_js
    assert "const runSeq = ++state.runSeq;" in app_js
    assert "if (runSeq !== state.runSeq) return;" in app_js
    assert "state.invState = null;" in app_js
    assert "state.threadId = null;" in app_js
    assert "state.payloadHash = null;" in app_js
    assert "graphView.clear(" in app_js
    assert "clear(message =" in graph_js
    assert "if (ctrl.signal.aborted)" in api_js


def test_report_export_sends_bearer_token():
    """The export route needs `Authorization: Bearer`; a bare navigation to it cannot send that header (401)."""
    app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
    api_js = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")

    assert not re.search(r"window\.open\([^)]*/export", app_js), "export must not navigate to the API URL directly"
    assert "api.getReportHtml(" in app_js
    method = api_js[api_js.index("async getReportHtml(") :]
    method = method[: method.index("\n  }\n")]
    assert "/export" in method and "this._authHeaders()" in method


def test_export_route_rejects_missing_token(client):
    # What the old `window.open(...)` export produced; tests/test_api.py covers the authenticated 200.
    resp = client.get("/api/v1/investigations/any-thread/export")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "UNAUTHORIZED: Bearer token required"


def test_reports_view_contract():
    """Disposition reports: authenticated fetches, escaped rows, senior-only forms, register CSV and STR badges."""
    app_js = (STATIC_DIR / "js" / "app.js").read_text(encoding="utf-8")
    api_js = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
    view_js = (STATIC_DIR / "js" / "reports-view.js").read_text(encoding="utf-8")
    assert 'navName === "reports"' in app_js and "renderReportsView(subView, api" in app_js
    for method in ("getReportRegister(", "getReportRegisterCsv(", "reassignInvestigation(", "recordStrFiling(",
                   "currentRole("):
        assert method in api_js
    csv_method = api_js[api_js.index("async getReportRegisterCsv("):]
    assert "this._authHeaders()" in csv_method[: csv_method.index("\n  }\n")]
    assert "/api/v1/reports?" in api_js and "/str-filing" in api_js and "/assignment" in api_js
    assert 'isSenior(api)' in view_js and '["senior_reviewer", "admin"]' in view_js
    assert "STR decision pending" in view_js and "Download CSV" in view_js
    assert not re.search(r"\$\{row\.[a-z_]+\}", view_js), "every register value goes through esc()"
    assert not re.search(r"window\.open\([^)]*/api/", view_js), "reports open through an authenticated fetch"
