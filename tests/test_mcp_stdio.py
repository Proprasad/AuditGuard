"""
Audit Wave 1, area 4: the stdio transport (each server as a subprocess, through the adapter's stdio connection) gives
the same results as in-process for all 12 tools and keeps the GuardedToolbox hook chain; the tool definitions the LLM
sees are pinned so a changed or poisoned description fails a test.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession

from src.mcp_servers import client as mcp_client
from src.mcp_servers.client import call_mcp_tool

ALERT = "ALT-SG3-D0001"
VOLATILE = {"drafted_at", "created_at", "payload_hash", "worksheet_id", "submitted_at"}
TOOL_LOCK = Path("config/tool_definitions.lock")
ROLES = ("c0_fixed", "rule_engine", "c1_single", "flow_tracer", "benign_investigator", "regulatory_analyst",
         "reporter_critic")


def _strip(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in VOLATILE}
    if isinstance(obj, list):
        return [_strip(v) for v in obj]
    return obj


async def _all_tools() -> dict[str, Any]:
    out: dict[str, Any] = {}

    async def call(key: str, server: str, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        out[key] = await call_mcp_tool(server, tool, params, timeout_s=60)
        return out[key]

    ctx = await call("alert", "bank-records", "get_alert_context", {"alert_id": ALERT})
    root = str(ctx["root_account"])
    txs = await call("txs", "bank-records", "get_account_transactions", {"account_id": root, "days_back": 90})
    await call("kyc", "bank-records", "get_kyc_profile", {"account_id": root})
    cp = next(r["receiver_account"] for r in txs["transactions"] if r["receiver_account"] != root)
    await call("cp", "bank-records", "get_counterparty_history", {"account_id": root, "counterparty_id": cp})
    await call("reg", "bank-records", "check_commercial_registry", {"entity_name": root, "account_id": root})
    edges = [{k: v for k, v in r.items() if k in ("tx_id", "sender_account", "receiver_account", "amount_inr",
                                                  "timestamp", "currency", "original_amount", "fx_rate_to_inr",
                                                  "channel")} for r in txs["transactions"]]
    run = await call("flows", "graph-engine", "find_candidate_fund_flows",
                     {"root_account": root, "transactions": edges, "time_window_days": 30, "max_hops": 4})
    await call("cons", "graph-engine", "compute_flow_conservation", {"paths": run["paths"][:3]})
    await call("cmp", "graph-engine", "compare_graph_runs", {"run_a": run, "run_b": run})
    await call("search", "compliance-kb", "search_regulations", {"query": "structuring below threshold", "top_k": 3})
    await call("clause", "compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
    await call("draft", "case-actions", "draft_disposition_report", {
        "alert_id": ALERT, "thread_id": "thr-stdio-parity", "recommended_disposition": "request_info",
        "recommendation_rationale": "Parity check.", "confidence_score": "0.50"})
    await call("submit", "case-actions", "submit_case_disposition", {
        "worksheet_id": "WS-NOPE", "approval_token": "bogus", "reviewer_id": "reviewer", "thread_id": "thr-x"})
    await call("schema_error", "compliance-kb", "get_clause_by_id", {"wrong": 1})
    return out


@pytest.mark.asyncio
async def test_stdio_matches_inprocess_for_all_twelve_tools(isolated_operational_db: Any, monkeypatch: Any) -> None:
    from src.config import settings
    from src.db.database import ensure_dev_alerts_seeded

    ensure_dev_alerts_seeded()
    inproc = await _all_tools()
    monkeypatch.setattr(settings, "mcp_transport", "stdio")
    try:
        stdio = await _all_tools()
        assert {k[0] for k in mcp_client._POOLED_SESSIONS} == {
            "bank-records", "graph-engine", "compliance-kb", "case-actions"}, "one pooled subprocess per server"
    finally:
        await mcp_client.close_mcp_client_pool()
    assert set(inproc) == set(stdio) and len(inproc) == 13
    for key in inproc:
        assert _strip(stdio[key]) == _strip(inproc[key]), key
    assert stdio["schema_error"]["error_code"] == "MCP_TOOL_ERROR"


@pytest.mark.asyncio
async def test_hooks_run_around_stdio_calls(isolated_operational_db: Any, monkeypatch: Any) -> None:
    from src.agent import tooling
    from src.agent.tooling import GuardedToolbox
    from src.config import get_policy, settings

    monkeypatch.setattr(settings, "mcp_transport", "stdio")
    order: list[str] = []
    real_pre, real_post, real_call = tooling.pre_tool_hook, tooling.post_tool_hook, ClientSession.call_tool

    def pre(*a: Any, **k: Any) -> Any:
        order.append("pre")
        return real_pre(*a, **k)

    def post(*a: Any, **k: Any) -> Any:
        order.append("post")
        return real_post(*a, **k)

    async def mcp(self: Any, *a: Any, **k: Any) -> Any:
        order.append("mcp")
        return await real_call(self, *a, **k)

    monkeypatch.setattr(tooling, "pre_tool_hook", pre)
    monkeypatch.setattr(tooling, "post_tool_hook", post)
    monkeypatch.setattr(ClientSession, "call_tool", mcp)
    try:
        ok = await GuardedToolbox("regulatory_analyst", get_policy().new_ledger(), "thr-stdio").call(
            "compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
        denied = await GuardedToolbox("regulatory_analyst", get_policy().new_ledger(), "thr-stdio").call(
            "bank-records", "get_kyc_profile", {"account_id": "ACC-1"})
    finally:
        await mcp_client.close_mcp_client_pool()
    assert ok["clause_id"] == "PMLA-2002-S3-P01" and denied["status"] == "error"
    assert order == ["pre", "mcp", "post", "pre"], "RBAC refusal never reaches the stdio server"


def _tool_definitions() -> dict[str, str]:
    from src.agent.tool_schemas import build_openai_tools

    return {
        role: hashlib.sha256(json.dumps(build_openai_tools(role), sort_keys=True).encode()).hexdigest()
        for role in ROLES
    }


def test_llm_visible_tool_definitions_are_pinned() -> None:
    """A changed tool description or schema (including a poisoned one) must be reviewed: refresh the lock."""
    locked = json.loads(TOOL_LOCK.read_text(encoding="utf-8"))
    assert _tool_definitions() == locked, (
        "LLM-visible tool definitions changed: review the diff, then refresh config/tool_definitions.lock "
        "(python -c \"from tests.test_mcp_stdio import write_tool_lock; write_tool_lock()\")")


def write_tool_lock() -> None:
    TOOL_LOCK.write_text(json.dumps(_tool_definitions(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
