"""
MCP client on LangChain MCP Adapters (`src/mcp_servers/client.py`): discovery, invocation, argument and response
contracts, error envelopes, correlation metadata, the security boundary (RBAC, budgets, pre/post hooks run in
`GuardedToolbox`, outside the adapter), concurrency, and the pooled streamable-HTTP lifecycle.
"""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.messages import ToolMessage
from langchain_core.tools import ToolException
from mcp import ClientSession

from src.mcp_servers import client as mcp_client
from src.mcp_servers.client import _SERVERS, call_mcp_tool
from src.observability.correlation import bind_correlation_id

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "compliance-kb": {"search_regulations", "get_clause_by_id"},
    "graph-engine": {"find_candidate_fund_flows", "compute_flow_conservation", "compare_graph_runs"},
    "bank-records": {"get_alert_context", "get_account_transactions", "get_kyc_profile", "get_counterparty_history",
                     "check_commercial_registry"},
    "case-actions": {"draft_disposition_report", "submit_case_disposition"},
}


@pytest.fixture()
def session_calls(monkeypatch: Any) -> list[dict[str, Any]]:
    """Every MCP tools/call the adapter makes: name, arguments and request _meta."""
    calls: list[dict[str, Any]] = []
    real = ClientSession.call_tool

    async def spy(self: Any, name: str, arguments: Any = None, *args: Any, **kw: Any) -> Any:
        calls.append({"name": name, "arguments": arguments, "meta": kw.get("meta")})
        return await real(self, name, arguments, *args, **kw)

    monkeypatch.setattr(ClientSession, "call_tool", spy)
    return calls


@pytest.fixture()
def adapter_loads(monkeypatch: Any) -> list[str]:
    """Servers whose tools were loaded through `langchain_mcp_adapters.tools.load_mcp_tools`."""
    loads: list[str] = []
    real = mcp_client.load_mcp_tools

    async def counting(session: Any, **kw: Any) -> Any:
        loads.append(str(kw.get("server_name")))
        return await real(session, **kw)

    monkeypatch.setattr(mcp_client, "load_mcp_tools", counting)
    return loads


# --------------------------------------------------------------------------- discovery and mapping


@pytest.mark.asyncio
async def test_adapter_discovers_every_tool_on_all_four_servers() -> None:
    assert set(_SERVERS) == set(EXPECTED_TOOLS)
    seen: dict[str, set[str]] = {}
    for server in _SERVERS:
        async with mcp_client._open_session(server, 30.0) as session:
            tools = await mcp_client._adapter_tools(server, session)
        seen[server] = set(tools)
        assert all(t.name == name for name, t in tools.items()), "adapter keeps the server's own tool names"
    assert seen == EXPECTED_TOOLS
    names = [n for tools in seen.values() for n in tools]
    assert len(names) == len(set(names)) == 12, "no tool name is published by two servers"


@pytest.mark.asyncio
async def test_calls_go_through_the_adapter_not_the_fastmcp_client(
    isolated_operational_db: Any, monkeypatch: Any, adapter_loads: list[str], session_calls: list[dict[str, Any]]
) -> None:
    import fastmcp

    def forbidden(*_a: Any, **_k: Any) -> None:
        raise AssertionError("fastmcp.Client must not be used for tool calls")

    monkeypatch.setattr(fastmcp.Client, "__init__", forbidden)
    res = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
    assert res["clause_id"] == "PMLA-2002-S3-P01"
    assert adapter_loads == ["compliance-kb"]
    assert session_calls == [{"name": "get_clause_by_id", "arguments": {"params": {"clause_id": "PMLA-2002-S3-P01"}},
                              "meta": None}]


@pytest.mark.asyncio
async def test_arguments_reach_the_server_unchanged(session_calls: list[dict[str, Any]]) -> None:
    params = {"query": "structuring below threshold", "top_k": 3, "decompose": True, "source_type": "all"}
    res = await call_mcp_tool("compliance-kb", "search_regulations", params)
    assert res["status"] == "ok" and session_calls[0]["arguments"] == {"params": params}


# --------------------------------------------------------------------------- error contracts


@pytest.mark.asyncio
async def test_error_envelopes() -> None:
    schema = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"wrong_field": 1})
    assert schema["error_code"] == "MCP_TOOL_ERROR" and schema["message"].startswith("2 validation errors")
    unknown_tool = await call_mcp_tool("compliance-kb", "no_such_tool", {"x": 1})
    assert unknown_tool["error_code"] == "MCP_TOOL_ERROR" and unknown_tool["message"] == "Unknown tool: 'no_such_tool'"
    unknown_server = await call_mcp_tool("nope", "search_regulations", {"query": "x"})
    assert unknown_server["error_code"] == "UNKNOWN_MCP_SERVER"
    app_error = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "NOPE-1"})
    assert app_error["error_code"] == "CLAUSE_NOT_FOUND", "tool-level error dicts pass through unchanged"
    read_timeout = await call_mcp_tool("compliance-kb", "search_regulations", {"query": "x"}, timeout_s=0.000001)
    assert read_timeout["error_code"] == "MCP_UNAVAILABLE" and read_timeout["message"].startswith("McpError: Timed out")
    for env in (schema, unknown_tool, unknown_server, app_error, read_timeout):
        assert env["status"] == "error"


@pytest.mark.asyncio
async def test_slow_call_times_out(monkeypatch: Any) -> None:
    real = ClientSession.call_tool

    async def slow(self: Any, *args: Any, **kw: Any) -> Any:
        await asyncio.sleep(2)
        return await real(self, *args, **kw)

    monkeypatch.setattr(ClientSession, "call_tool", slow)
    res = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"}, timeout_s=0.3)
    assert res["error_code"] in ("MCP_TIMEOUT", "MCP_UNAVAILABLE") and res["status"] == "error"


@pytest.mark.asyncio
async def test_transport_failure_in_an_exception_group_is_unavailable(monkeypatch: Any) -> None:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def broken(_server: str, _timeout: float) -> Any:
        import builtins

        group = getattr(builtins, "BaseExceptionGroup", None) or __import__("exceptiongroup").BaseExceptionGroup
        raise group("tg", [httpx.ConnectError("All connection attempts failed")])
        yield  # pragma: no cover

    monkeypatch.setattr(mcp_client, "_open_session", broken)
    res = await call_mcp_tool("bank-records", "get_alert_context", {"alert_id": "ALT-1"})
    assert res["error_code"] == "MCP_UNAVAILABLE" and res["message"] == "ConnectError: All connection attempts failed"


@pytest.mark.asyncio
async def test_programming_errors_are_not_disguised_as_outages(monkeypatch: Any) -> None:
    async def bug(*_a: Any, **_k: Any) -> Any:
        raise KeyError("bug in our code")

    monkeypatch.setattr(mcp_client, "_adapter_tools", bug)
    with pytest.raises(KeyError):
        await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})


def test_response_normalisation() -> None:
    def msg(content: Any, artifact: Any = None) -> ToolMessage:
        return ToolMessage(content=content, artifact=artifact, tool_call_id="t")

    structured = {"status": "ok", "x": 1}
    assert mcp_client._unwrap("s", "t", msg([{"type": "text", "text": "{}"}], {"structured_content": structured})) \
        == structured
    assert mcp_client._unwrap("s", "t", msg([{"type": "text", "text": '{"a": 1}'}])) == {"a": 1}
    assert mcp_client._unwrap("s", "t", msg([{"type": "text", "text": "[1, 2]"}])) == {"result": [1, 2]}
    assert mcp_client._unwrap("s", "t", msg([{"type": "text", "text": "plain"}]))["error_code"] == "MCP_EMPTY_RESULT"
    assert mcp_client._unwrap("s", "t", msg([]))["error_code"] == "MCP_EMPTY_RESULT"
    exc = ToolException("x")
    exc.tool_content = [{"type": "text", "text": "a"}, {"type": "image", "base64": "zz"}, {"type": "text", "text": "b"}]
    assert mcp_client._tool_error("s", "t", exc)["message"] == "a  b", "blocks joined like the previous client"
    empty = ToolException("x")
    empty.tool_content = []
    assert mcp_client._tool_error("s", "t", empty)["message"] == "tool reported an error"


# --------------------------------------------------------------------------- correlation and concurrency


@pytest.mark.asyncio
async def test_concurrent_calls_keep_their_own_correlation_ids(session_calls: list[dict[str, Any]]) -> None:
    async def one(i: int) -> dict[str, Any]:
        bind_correlation_id(f"corr-{i:04d}")
        server, tool, params = [
            ("compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"}),
            ("compliance-kb", "search_regulations", {"query": "tipping off", "top_k": 2}),
        ][i % 2]
        return await call_mcp_tool(server, tool, params)

    results = await asyncio.gather(*(one(i) for i in range(8)))
    sequential = [await one(i) for i in range(2)]
    assert all(r == sequential[i % 2] for i, r in enumerate(results)), "concurrent results equal sequential ones"
    metas = {c["meta"]["correlation_id"] for c in session_calls}
    assert {f"corr-{i:04d}" for i in range(8)} <= metas


# --------------------------------------------------------------------------- the security boundary stays outside


@pytest.mark.asyncio
async def test_rbac_and_budget_rejections_never_reach_the_adapter(
    adapter_loads: list[str], session_calls: list[dict[str, Any]]
) -> None:
    from src.agent.tooling import GuardedToolbox
    from src.config import get_policy

    denied = await GuardedToolbox("regulatory_analyst", get_policy().new_ledger(), "thr-mig-rbac").call(
        "bank-records", "get_kyc_profile", {"account_id": "ACC-1"})
    assert denied["status"] == "error" and denied["error_code"] not in ("MCP_TOOL_ERROR", "MCP_UNAVAILABLE")
    ledger = get_policy().new_ledger()
    while ledger.try_consume_tool_call().allowed:
        pass
    exhausted = await GuardedToolbox("c1_single", ledger, "thr-mig-budget").call(
        "compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
    assert exhausted["error_code"] == "BUDGET_EXCEEDED"
    sub = GuardedToolbox("flow_tracer", get_policy().new_ledger(), "thr-mig-sub", allowed_tool_budget=0)
    assert (await sub.call("bank-records", "get_alert_context", {"alert_id": "A"}))["error_code"] == \
        "SPECIALIST_BUDGET_EXCEEDED"
    assert adapter_loads == [] and session_calls == [], "rejected calls never open an MCP session"


@pytest.mark.asyncio
async def test_pre_hook_then_adapter_then_post_hook(monkeypatch: Any) -> None:
    from src.agent import tooling
    from src.agent.tooling import GuardedToolbox
    from src.config import get_policy

    order: list[str] = []
    real_pre, real_post, real_call = tooling.pre_tool_hook, tooling.post_tool_hook, ClientSession.call_tool

    def pre(*a: Any, **k: Any) -> Any:
        order.append("pre_tool_hook")
        return real_pre(*a, **k)

    def post(*a: Any, **k: Any) -> Any:
        order.append("post_tool_hook")
        return real_post(*a, **k)

    async def mcp(self: Any, *a: Any, **k: Any) -> Any:
        order.append("mcp_tools_call")
        return await real_call(self, *a, **k)

    monkeypatch.setattr(tooling, "pre_tool_hook", pre)
    monkeypatch.setattr(tooling, "post_tool_hook", post)
    monkeypatch.setattr(ClientSession, "call_tool", mcp)
    res = await GuardedToolbox("regulatory_analyst", get_policy().new_ledger(), "thr-mig-order").call(
        "compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
    assert res["clause_id"] == "PMLA-2002-S3-P01"
    assert order == ["pre_tool_hook", "mcp_tools_call", "post_tool_hook"]


# --------------------------------------------------------------------------- pooled streamable HTTP lifecycle


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _start_bank_records(port: int, db: Any) -> subprocess.Popen[bytes]:
    env = {**os.environ, "MCP_BANK_RECORDS_PORT": str(port), "SQLITE_DB_PATH": str(db)}
    proc = subprocess.Popen(  # noqa: S603 - fixed module, test-owned port
        [sys.executable, "-m", "src.mcp_servers.bank_records"], cwd=ROOT, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                await asyncio.sleep(0.5)
                return proc
        assert proc.poll() is None, "MCP server exited early"
        await asyncio.sleep(0.3)
    proc.kill()
    pytest.fail("MCP server did not start")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.mark.asyncio
async def test_pooled_http_session_reuse_failure_recovery_and_cleanup(
    isolated_operational_db: Any, monkeypatch: Any, adapter_loads: list[str]
) -> None:
    from src.config import settings

    port = _free_port()
    monkeypatch.setattr(settings, "mcp_transport", "http")
    monkeypatch.setattr(settings, "mcp_host", "127.0.0.1")
    monkeypatch.setattr(settings, "mcp_bank_records_port", port)
    params = {"alert_id": "ALT-2026-0412"}
    proc = await _start_bank_records(port, isolated_operational_db)
    mcp_client.open_mcp_client_pool()
    try:
        results = await asyncio.gather(
            *(call_mcp_tool("bank-records", "get_alert_context", params, timeout_s=20) for _ in range(5)))
        assert all(r.get("status") == "ok" and r == results[0] for r in results)
        assert len(mcp_client._POOLED_SESSIONS) == 1 and adapter_loads == ["bank-records"], "one pooled session"
        _stop(proc)
        down = await call_mcp_tool("bank-records", "get_alert_context", params, timeout_s=5)
        assert down["error_code"] in ("MCP_UNAVAILABLE", "MCP_TIMEOUT")
        assert not mcp_client._POOLED_SESSIONS, "a failed pooled session is evicted"
        proc = await _start_bank_records(port, isolated_operational_db)
        again = await call_mcp_tool("bank-records", "get_alert_context", params, timeout_s=20)
        assert again == results[0], "the pool reconnects after a server restart"
    finally:
        await mcp_client.close_mcp_client_pool()
        _stop(proc)
    assert not mcp_client._POOLED_SESSIONS and not mcp_client._POOL_ACTIVE
