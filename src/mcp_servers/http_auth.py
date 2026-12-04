"""
Internal HMAC service authentication for FastMCP HTTP servers (`8010-8013`).

Prevents unauthenticated direct HTTP calls to internal MCP endpoints when `MCP_TRANSPORT=http`.
"""

from __future__ import annotations

import hashlib
import hmac
import sys
import json
import os
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
import uvicorn
from fastmcp import FastMCP

from src.config import get_hmac_secret
from src.observability.scrape_auth import scrape_allowed

MCP_TOKEN_HEADER = "x-auditguard-mcp-token"  # noqa: S105 - HTTP header name, not a secret
Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def mcp_service_token() -> str:
    override = os.getenv("MCP_SERVICE_TOKEN", "").strip()
    if override:
        return override
    return hmac.new(get_hmac_secret(), b"auditguard-mcp-service-v1", hashlib.sha256).hexdigest()


async def _respond(send: Send, status: int, content_type: str, body: bytes) -> None:
    headers = [(b"content-type", content_type.encode("latin1"))]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class McpServiceAuthApp:
    """
    Pure ASGI wrapper enforcing `X-AuditGuard-MCP-Token` constant-time verification on HTTP requests. `GET /metrics`
    is the one other route: this process's Prometheus metrics, under the same scrape rules as the API's.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") == "http":
            headers = {
                bytes(k).decode("latin1").lower(): bytes(v).decode("latin1")
                for k, v in scope.get("headers", ())
            }
            if scope.get("path") == "/metrics":
                host = str((scope.get("client") or ("",))[0])
                if not scrape_allowed(host, headers.get("authorization")):
                    await _respond(send, 401, "text/plain", b"UNAUTHORIZED: metrics access denied")
                    return
                await _respond(send, 200, CONTENT_TYPE_LATEST, generate_latest())
                return
            provided = headers.get(MCP_TOKEN_HEADER, "")
            if not provided or not hmac.compare_digest(provided, mcp_service_token()):
                body = json.dumps(
                    {
                        "status": "error",
                        "error_code": "MCP_UNAUTHORIZED",
                        "message": "missing or invalid X-AuditGuard-MCP-Token header",
                    }
                ).encode("utf-8")
                await _respond(send, 401, "application/json", body)
                return
        await self._app(scope, receive, send)


def build_authenticated_mcp_app(mcp_server: FastMCP) -> McpServiceAuthApp:
    inner = mcp_server.http_app(transport="streamable-http")
    return McpServiceAuthApp(inner)


def serve_mcp(mcp_server: FastMCP, port: int) -> None:
    """
    Server entrypoint. `--stdio`: MCP over stdin/stdout for local development (`MCP_TRANSPORT=stdio`; the parent
    process owns the pipe, so no network exposure and no token). Otherwise: authenticated streamable HTTP.
    """
    if "--stdio" in sys.argv[1:]:
        mcp_server.run(transport="stdio", show_banner=False)
        return
    serve_mcp_http(mcp_server, port=port)


def serve_mcp_http(mcp_server: FastMCP, port: int, host: str = "0.0.0.0") -> None:  # noqa: S104 - container bind
    uvicorn.run(build_authenticated_mcp_app(mcp_server), host=host, port=port, log_level="warning")
