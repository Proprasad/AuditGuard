"""T2: MCP contract tests - every call goes through the real FastMCP protocol client (no raw `.fn`)."""

import pytest

from src.db.database import get_db
from src.mcp_servers.client import call_mcp_tool


@pytest.mark.asyncio
async def test_compliance_kb_happy_and_missing():
    res = await call_mcp_tool("compliance-kb", "search_regulations", {"query": "scatter gather PMLA", "top_k": 3})
    assert len(res["clauses"]) >= 1
    missing = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "NON-EXISTENT-999"})
    assert missing["relevance_score"] == 0.0 and missing["source"] == "unknown"


@pytest.mark.asyncio
async def test_bank_records_happy_and_not_found():
    ctx = await call_mcp_tool("bank-records", "get_alert_context", {"alert_id": "ALT-2026-0412"})
    assert ctx["alert_id"] == "ALT-2026-0412" and len(ctx["transactions"]) >= 3

    with get_db() as conn:
        account_id = conn.execute("SELECT account_id FROM accounts ORDER BY account_id LIMIT 1").fetchone()[0]
    kyc = await call_mcp_tool("bank-records", "get_kyc_profile", {"account_id": account_id})
    assert kyc["account_id"] == account_id

    missing = await call_mcp_tool("bank-records", "get_kyc_profile", {"account_id": "ACC-DOES-NOT-EXIST"})
    assert missing["error_code"] == "ACCOUNT_NOT_FOUND"
    unknown = await call_mcp_tool("bank-records", "get_alert_context", {"alert_id": "ALT-NOPE-1"})
    assert unknown["error_code"] == "INVALID_ALERT_ID"


@pytest.mark.asyncio
async def test_graph_engine_bounds_error():
    res = await call_mcp_tool(
        "graph-engine",
        "find_candidate_fund_flows",
        {"root_account": "ACC-1", "transactions": [], "time_window_days": 365, "max_hops": 3},
    )
    assert res["status"] == "error" and res["error_code"] == "POLICY_BOUNDS_EXCEEDED"


@pytest.mark.asyncio
async def test_case_actions_draft_and_reject_invalid_token():
    draft = await call_mcp_tool(
        "case-actions",
        "draft_disposition_report",
        {
            "alert_id": "ALT-TEST-1",
            "recommended_disposition": "escalate_str",
            "recommendation_rationale": "Test rationale",
            "confidence_score": 0.85,
            "regulatory_citations": ["PMLA-2002-S13"],
        },
    )
    assert draft["worksheet_id"].startswith("DWS-") and len(draft["payload_hash"]) == 64
    bad = await call_mcp_tool(
        "case-actions",
        "submit_case_disposition",
        {
            "worksheet_id": draft["worksheet_id"],
            "approval_token": "APPROVE:badhash:badsig",
            "reviewer_id": "analyst_01",
            "thread_id": "thr-test",
        },
    )
    assert bad["success"] is False and "Approval rejected" in bad["error"]


@pytest.mark.asyncio
async def test_invalid_arguments_are_a_typed_error_not_an_exception():
    res = await call_mcp_tool("bank-records", "get_alert_context", {"bogus": 1})
    assert res["status"] == "error" and res["error_code"] == "MCP_TOOL_ERROR"


@pytest.mark.asyncio
async def test_unknown_server_and_unknown_tool_are_typed_errors():
    assert (await call_mcp_tool("nope", "x", {}))["error_code"] == "UNKNOWN_MCP_SERVER"
    assert (await call_mcp_tool("bank-records", "no_such_tool", {}))["status"] == "error"


@pytest.mark.asyncio
async def test_unreachable_http_server_is_mcp_unavailable(monkeypatch):
    from src.config import settings

    monkeypatch.setattr(settings, "mcp_transport", "http")
    monkeypatch.setattr(settings, "mcp_bank_records_port", 1)
    res = await call_mcp_tool("bank-records", "get_alert_context", {"alert_id": "ALT-2026-0412"}, timeout_s=3)
    assert res["status"] == "error" and res["error_code"] in {"MCP_UNAVAILABLE", "MCP_TIMEOUT"}


@pytest.mark.asyncio
async def test_bank_records_transactions_counterparty_and_registry():
    ctx = await call_mcp_tool("bank-records", "get_alert_context", {"alert_id": "ALT-2026-0412"})
    root = ctx["root_account"]
    peer = (
        ctx["network_accounts"][1]
        if len(ctx["network_accounts"]) > 1
        else ctx["transactions"][0]["receiver_account"]
    )

    tx_res = await call_mcp_tool(
        "bank-records", "get_account_transactions", {"account_id": root, "days_back": 30, "limit": 25}
    )
    assert tx_res["status"] == "ok" and tx_res["total_transactions"] >= 1

    cp_res = await call_mcp_tool(
        "bank-records", "get_counterparty_history", {"account_id": root, "counterparty_id": peer, "days_back": 365}
    )
    assert cp_res["status"] == "ok" and cp_res["evidence_id"].startswith("CP-")

    reg_res = await call_mcp_tool(
        "bank-records", "check_commercial_registry", {"entity_name": "Unknown Test Co", "account_id": root}
    )
    assert reg_res["status"] == "ok" and "is_registered" in reg_res


@pytest.mark.asyncio
async def test_graph_engine_conservation_and_compare_runs():
    edges = [
        {
            "tx_id": "TX-1",
            "sender": "A0",
            "receiver": "M1",
            "amount_inr": "500000.00",
            "timestamp": "2026-02-01T10:00:00Z",
        },
        {
            "tx_id": "TX-2",
            "sender": "A0",
            "receiver": "M2",
            "amount_inr": "500000.00",
            "timestamp": "2026-02-01T11:00:00Z",
        },
        {
            "tx_id": "TX-3",
            "sender": "M1",
            "receiver": "B0",
            "amount_inr": "480000.00",
            "timestamp": "2026-02-03T10:00:00Z",
        },
        {
            "tx_id": "TX-4",
            "sender": "M2",
            "receiver": "B0",
            "amount_inr": "480000.00",
            "timestamp": "2026-02-12T10:00:00Z",
        },
    ]
    run_narrow = await call_mcp_tool(
        "graph-engine",
        "find_candidate_fund_flows",
        {"root_account": "A0", "transactions": edges, "time_window_days": 5, "max_hops": 3, "amount_tolerance": "0.10"},
    )
    run_wide = await call_mcp_tool(
        "graph-engine",
        "find_candidate_fund_flows",
        {
            "root_account": "A0",
            "transactions": edges,
            "time_window_days": 20,
            "max_hops": 4,
            "amount_tolerance": "0.10",
        },
    )
    assert run_wide["status"] == "ok" and len(run_wide["paths"]) >= 1

    cons = await call_mcp_tool(
        "graph-engine",
        "compute_flow_conservation",
        {"paths": run_wide["paths"], "amount_tolerance": "0.10"},
    )
    assert cons["status"] == "ok" and cons["conservation_satisfied"] is True

    cmp_res = await call_mcp_tool(
        "graph-engine",
        "compare_graph_runs",
        {"run_a": run_narrow, "run_b": run_wide},
    )
    assert cmp_res["status"] == "ok" and "new_paths_in_b" in cmp_res


@pytest.mark.asyncio
async def test_every_mcp_tool_has_read_write_annotations_and_least_privilege():
    from fastmcp import Client

    from src.agent.tool_schemas import TOOL_ACCESS_MODES, TOOL_SPECS
    from src.guardrails.hooks import AGENT_TOOL_ALLOWLIST
    from src.mcp_servers import bank_records, case_actions, compliance_kb, graph_engine

    expected_ro = {
        "compliance-kb": (compliance_kb.mcp, True, {"search_regulations", "get_clause_by_id"}),
        "graph-engine": (
            graph_engine.mcp,
            True,
            {"find_candidate_fund_flows", "compute_flow_conservation", "compare_graph_runs"},
        ),
        "bank-records": (
            bank_records.mcp,
            True,
            {
                "get_alert_context",
                "get_account_transactions",
                "get_kyc_profile",
                "get_counterparty_history",
                "check_commercial_registry",
            },
        ),
        "case-actions": (case_actions.mcp, False, {"draft_disposition_report", "submit_case_disposition"}),
    }
    for srv_name, (mcp_obj, is_ro, expected_names) in expected_ro.items():
        async with Client(mcp_obj) as c:
            tools = await c.list_tools()
        names = {t.name for t in tools}
        assert names == expected_names, f"{srv_name} tools mismatch: {names}"
        for t in tools:
            assert t.annotations is not None, f"{srv_name}.{t.name} missing MCP annotations"
            ro_val = getattr(t.annotations, "read_only_hint", None)
            if ro_val is None:
                ro_val = t.annotations.readOnlyHint
            assert ro_val is is_ro, f"{srv_name}.{t.name} read_only_hint != {is_ro}"

    for name in TOOL_SPECS:
        assert TOOL_ACCESS_MODES[name] == "read"
    assert TOOL_ACCESS_MODES["draft_disposition_report"] == "write"
    assert TOOL_ACCESS_MODES["submit_case_disposition"] == "write"

    for c2_role in ("flow_tracer", "benign_investigator", "regulatory_analyst"):
        for allowed_tool in AGENT_TOOL_ALLOWLIST[c2_role]:
            assert TOOL_ACCESS_MODES[allowed_tool] == "read", f"{c2_role} must not hold write tool {allowed_tool}"
