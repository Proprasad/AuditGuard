"""
Unified MCP tool client. Tools are invoked through LangChain MCP Adapters (`langchain-mcp-adapters`).

Every call opens (or reuses) a standard MCP `ClientSession`, loads the server's tools with
`langchain_mcp_adapters.tools.load_mcp_tools`, and invokes the adapter tool for `(server, tool)`:

* `MCP_TRANSPORT=http`      -> the adapter's streamable-HTTP session (`langchain_mcp_adapters.sessions.create_session`)
                               to the separately running FastMCP servers; while the API lifespan pool is open, one
                               session per server is reused, like the previous pooled clients.
* `MCP_TRANSPORT=inprocess` -> FastMCP's in-memory transport against the very same `FastMCP` server objects, opened per
                               call in the caller's context (eval overlays are context variables), so tool discovery,
                               argument validation and result serialisation are the real MCP code path. The adapter
                               has no in-memory connection type, so it is handed this session.

The adapter tools are internal: they are never bound to a model. Callers keep using `call_mcp_tool`, after RBAC,
budgets, validation, hydration and the pre-tool hooks in `GuardedToolbox`. There are no raw `.fn` calls and no silent
fallbacks: any transport/tool failure is returned as an explicit, typed error envelope (`status="error"`,
`error_code`, `error`) that callers must treat as missing evidence.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from datetime import timedelta
import importlib
import json
import logging
import os
import time
from typing import Any, Optional, cast

import anyio
from fastmcp.client.transports import FastMCPTransport
from fastmcp.exceptions import FastMCPError
import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, ToolException
from langchain_mcp_adapters.sessions import StreamableHttpConnection, create_session
from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool, load_mcp_tools
from mcp import ClientSession
from mcp.shared.exceptions import McpError
from mcp.types import Tool as MCPTool

from src.config import get_policy, settings
from src.mcp_servers.http_auth import MCP_TOKEN_HEADER, mcp_service_token
from src.observability.correlation import current_correlation_id
from src.observability.metrics import MCP_TOOL_CALLS_TOTAL, MCP_TOOL_DURATION

# Failures of the MCP transport or the remote tool, returned as an `MCP_UNAVAILABLE` envelope. A failed connection or
# session surfaces as one of these (anyio task groups may wrap it in an exception group; see `_leaf`). Anything else
# (a TypeError, KeyError, ... in our own code) is a programming error and propagates instead of being disguised as an
# outage (audit AG2-29).
_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (
    McpError,
    FastMCPError,
    httpx.HTTPError,
    OSError,
    RuntimeError,
    anyio.ClosedResourceError,
    anyio.BrokenResourceError,
    anyio.EndOfStream,
)

logger = logging.getLogger("auditguard.mcp")

_SERVERS: dict[str, str] = {
    "compliance-kb": "src.mcp_servers.compliance_kb",
    "graph-engine": "src.mcp_servers.graph_engine",
    "bank-records": "src.mcp_servers.bank_records",
    "case-actions": "src.mcp_servers.case_actions",
}
_POOL_ACTIVE: bool = False
# (server, url) -> (pooled HTTP session, its exit stack, the adapter tools bound to it)
_HTTP_SESSIONS: dict[tuple[str, str], tuple[ClientSession, AsyncExitStack, dict[str, BaseTool]]] = {}
_HTTP_LOCKS: dict[str, asyncio.Lock] = {}


def open_mcp_client_pool() -> None:
    global _POOL_ACTIVE
    _POOL_ACTIVE = True


async def close_mcp_client_pool() -> None:
    global _POOL_ACTIVE
    _POOL_ACTIVE = False
    entries = list(_HTTP_SESSIONS.values())
    _HTTP_SESSIONS.clear()
    _HTTP_LOCKS.clear()
    for _session, stack, _tools in entries:
        try:
            await stack.aclose()
        except Exception:  # noqa: BLE001 - best-effort shutdown cleanup
            logger.debug("ignored error closing pooled MCP session", exc_info=True)


def _port(server: str) -> int:
    return {
        "compliance-kb": settings.mcp_compliance_kb_port,
        "graph-engine": settings.mcp_graph_engine_port,
        "bank-records": settings.mcp_bank_records_port,
        "case-actions": settings.mcp_case_actions_port,
    }[server]


def _host(server: str) -> str:
    env_key = f"MCP_{server.upper().replace('-', '_')}_HOST"
    return os.getenv(env_key) or settings.mcp_host


def _http_url(server: str) -> str:
    return f"http://{_host(server)}:{_port(server)}/mcp"


def _http_connection(server: str, timeout: float) -> StreamableHttpConnection:
    return {
        "transport": "streamable_http",
        "url": _http_url(server),
        "headers": {MCP_TOKEN_HEADER: mcp_service_token()},
        "session_kwargs": {"read_timeout_seconds": timedelta(seconds=timeout)},
    }


@asynccontextmanager
async def _open_session(server: str, timeout: float) -> AsyncIterator[ClientSession]:
    """An initialized MCP session to `server` on the configured transport (request read timeout = `timeout`)."""
    if settings.mcp_transport == "http":
        async with create_session(_http_connection(server, timeout)) as session:
            await session.initialize()
            yield session
        return
    transport = FastMCPTransport(importlib.import_module(_SERVERS[server]).mcp)
    async with transport.connect_session(read_timeout_seconds=timedelta(seconds=timeout)) as session:
        await session.initialize()
        yield session


class _CorrelatedSession:
    """
    The MCP session handed to the adapter. It forwards everything unchanged and only adds the caller's correlation id
    as MCP request `_meta` on `tools/call` (the adapter does not pass `meta` itself). The id is read at call time from
    the calling task's context, so one pooled session serves concurrent calls with different ids correctly.
    """

    def __init__(self, inner: ClientSession) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def call_tool(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
        read_timeout_seconds: Optional[timedelta] = None,
        progress_callback: Any = None,
        *,
        meta: Optional[dict[str, Any]] = None,
    ) -> Any:
        cid = current_correlation_id()
        merged = {**(meta or {}), "correlation_id": cid} if cid else meta
        return await self._inner.call_tool(name, arguments, read_timeout_seconds, progress_callback, meta=merged)


async def _adapter_tools(server: str, session: ClientSession) -> dict[str, BaseTool]:
    """`tool name -> adapter tool` for one server; names are kept exactly as the server publishes them."""
    tools = await load_mcp_tools(
        cast(ClientSession, _CorrelatedSession(session)), server_name=server, handle_tool_errors=False
    )
    return {t.name: t for t in tools}


def _adapter_tool(server: str, tool: str, session: ClientSession, tools: dict[str, BaseTool]) -> BaseTool:
    """The discovered adapter tool, or (for a name the server does not publish) one that lets the server reject it."""
    found = tools.get(tool)
    if found is not None:
        return found
    unknown = MCPTool(name=tool, inputSchema={"type": "object", "properties": {}})
    return convert_mcp_tool_to_langchain_tool(
        cast(ClientSession, _CorrelatedSession(session)), unknown, server_name=server, handle_tool_errors=False
    )


async def _get_pooled_http_session(server: str, timeout: float) -> tuple[ClientSession, dict[str, BaseTool]]:
    url = _http_url(server)
    key = (server, url)
    lock = _HTTP_LOCKS.setdefault(server, asyncio.Lock())
    async with lock:
        existing = _HTTP_SESSIONS.get(key)
        if existing is not None:
            return existing[0], existing[2]
        stack = AsyncExitStack()
        try:
            session = await stack.enter_async_context(
                cast(AbstractAsyncContextManager[ClientSession], _open_session(server, timeout))
            )
            tools = await _adapter_tools(server, session)
        except BaseException:
            await stack.aclose()
            raise
        _HTTP_SESSIONS[key] = (session, stack, tools)
        return session, tools


async def _evict_pooled_http_session(server: str) -> None:
    url = _http_url(server)
    entry = _HTTP_SESSIONS.pop((server, url), None)
    if entry is not None:
        try:
            await entry[1].aclose()
        except Exception:  # noqa: BLE001 - best-effort eviction cleanup
            logger.debug("ignored error evicting pooled MCP session", exc_info=True)


def error_envelope(server: str, tool: str, code: str, message: str) -> dict[str, Any]:
    logger.warning("MCP tool error server=%s tool=%s code=%s message=%s", server, tool, code, message)
    return {
        "status": "error",
        "success": False,
        "error_code": code,
        "message": message,
        "error": message,
        "server": server,
        "tool": tool,
    }


def _block_text(block: Any) -> str:
    if isinstance(block, dict):
        return str(block.get("text") or "") if block.get("type") == "text" else ""
    return str(getattr(block, "text", "") or "")


def _blocks(content: Any) -> list[Any]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return list(content or [])


def _unwrap(server: str, tool: str, message: ToolMessage) -> dict[str, Any]:
    """Adapter result -> the client's result contract (structured content first, then a JSON text block)."""
    artifact = message.artifact if isinstance(message.artifact, dict) else {}
    structured = artifact.get("structured_content")
    if isinstance(structured, dict):
        return structured
    for block in _blocks(message.content):
        block_text = _block_text(block)
        if block_text:
            try:
                parsed = json.loads(block_text)
            except json.JSONDecodeError:
                break
            return parsed if isinstance(parsed, dict) else {"result": parsed}
    return error_envelope(server, tool, "MCP_EMPTY_RESULT", "tool returned no structured content")


def _tool_error(server: str, tool: str, exc: ToolException) -> dict[str, Any]:
    """An MCP `isError=True` result (raised by the adapter with its content blocks) -> `MCP_TOOL_ERROR`."""
    content = getattr(exc, "tool_content", None)
    text = " ".join(_block_text(b) for b in content)[:500] if content is not None else str(exc)[:500]
    return error_envelope(server, tool, "MCP_TOOL_ERROR", text or "tool reported an error")


def _leaf(exc: BaseException) -> BaseException:
    """The first leaf of an (anyio) exception group; other exceptions unchanged (duck-typed for Python 3.10)."""
    nested = getattr(exc, "exceptions", None)
    while isinstance(nested, tuple) and nested and isinstance(nested[0], BaseException):
        exc = nested[0]
        nested = getattr(exc, "exceptions", None)
    return exc


async def _invoke(adapter_tool: BaseTool, tool: str, params: dict[str, Any], timeout: float) -> ToolMessage:
    call = {"name": tool, "args": {"params": params}, "id": f"mcp-{tool}", "type": "tool_call"}
    result = await asyncio.wait_for(adapter_tool.ainvoke(call), timeout=timeout)
    if not isinstance(result, ToolMessage):  # a ToolCall input always yields a ToolMessage
        raise TypeError(f"adapter returned {type(result).__name__}, expected ToolMessage")
    return result


async def call_mcp_tool(
    server: str, tool: str, params: dict[str, Any], timeout_s: float | None = None
) -> dict[str, Any]:
    """Invoke `tool` on `server` through the MCP protocol. Never raises for transport/tool failures."""
    started = time.perf_counter()
    result = await _call_mcp_tool(server, tool, params, timeout_s)
    status = str(result.get("error_code") or "error") if result.get("status") == "error" else "ok"
    MCP_TOOL_CALLS_TOTAL.labels(server=server, tool=tool, status=status).inc()
    MCP_TOOL_DURATION.labels(server=server, tool=tool).observe(time.perf_counter() - started)
    return result


async def _call_mcp_tool(
    server: str, tool: str, params: dict[str, Any], timeout_s: float | None
) -> dict[str, Any]:
    if server not in _SERVERS:
        return error_envelope(server, tool, "UNKNOWN_MCP_SERVER", f"unknown MCP server {server!r}")
    timeout = timeout_s if timeout_s is not None else float(get_policy().timeouts.mcp_call_seconds)
    use_pool = _POOL_ACTIVE and settings.mcp_transport == "http"
    try:
        if use_pool:
            session, tools = await asyncio.wait_for(_get_pooled_http_session(server, timeout), timeout=timeout)
            message = await _invoke(_adapter_tool(server, tool, session, tools), tool, params, timeout)
        else:
            async with _open_session(server, timeout) as session:
                tools = await _adapter_tools(server, session)
                message = await _invoke(_adapter_tool(server, tool, session, tools), tool, params, timeout)
        return _unwrap(server, tool, message)
    except ToolException as exc:
        return _tool_error(server, tool, exc)
    except BaseException as raw:  # noqa: BLE001 - classified below; programming errors are re-raised
        leaf = _leaf(raw)
        if isinstance(leaf, ToolException):
            return _tool_error(server, tool, leaf)
        if isinstance(leaf, asyncio.TimeoutError):
            if use_pool:
                await _evict_pooled_http_session(server)
            logger.warning("MCP timeout server=%s tool=%s after %ss", server, tool, timeout)
            return error_envelope(server, tool, "MCP_TIMEOUT", f"{server}.{tool} timed out after {timeout}s")
        if isinstance(leaf, _TRANSPORT_ERRORS):
            if use_pool:
                await _evict_pooled_http_session(server)
            logger.warning("MCP transport failure server=%s tool=%s: %s", server, tool, leaf)
            return error_envelope(server, tool, "MCP_UNAVAILABLE", f"{type(leaf).__name__}: {leaf}"[:300])
        if leaf is raw:
            raise
        raise leaf from raw  # a programming error surfaces as itself, not as the transport's exception group
