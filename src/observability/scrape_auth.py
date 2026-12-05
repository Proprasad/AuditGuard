"""Who may read `/metrics` (API and MCP servers): the `METRICS_TOKEN` bearer, or private hosts when none is set."""

from __future__ import annotations

import hmac

from src.config import settings

_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}
_PRIVATE_PREFIXES = ("172.", "192.168.", "10.")


def bearer_token(authorization: str | None) -> str:
    scheme, _, value = (authorization or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def scrape_allowed(client_host: str, authorization: str | None) -> bool:
    configured = settings.metrics_token.get_secret_value().strip() if settings.metrics_token else ""
    if configured:
        return hmac.compare_digest(bearer_token(authorization).encode(), configured.encode())
    return client_host in _LOCAL_HOSTS or client_host.startswith(_PRIVATE_PREFIXES)
