"""Prometheus metrics of the API process (low-cardinality labels only) and the gauges refreshed at scrape time."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from prometheus_client import Counter, Gauge, Histogram
from pydantic import BaseModel, ConfigDict
import yaml

from src.core.canonical import utc_now
from src.db.database import get_ro_db

ALERTS_CONFIG = Path(__file__).resolve().parents[2] / "config" / "alerts.yaml"

TOOL_CALLS_TOTAL = Counter("auditguard_tool_calls_total", "Total MCP tool calls executed", ["mode"])
CITATIONS_VERIFIED = Counter("auditguard_citations_verified_total", "Total regulatory citations verified", ["status"])
FIRST_SSE_EVENT = Histogram(
    "auditguard_first_sse_event_seconds", "Time from opening an event stream to its first event",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
PENDING_APPROVALS = Gauge("auditguard_pending_approvals", "Investigations waiting at the human gate")
OLDEST_PENDING_APPROVAL = Gauge(
    "auditguard_oldest_pending_approval_seconds", "Age of the oldest investigation waiting at the human gate"
)
ALERT_THRESHOLD = Gauge("auditguard_alert_threshold", "Alert thresholds from config/alerts.yaml", ["name"])


class AlertConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thresholds: dict[str, Decimal]


@lru_cache(maxsize=1)
def alert_config() -> AlertConfig:
    return AlertConfig.model_validate(yaml.safe_load(ALERTS_CONFIG.read_text(encoding="utf-8")))


def refresh_scrape_gauges() -> None:
    """Values read when Prometheus scrapes: configured thresholds and the approval queue."""
    for name, value in alert_config().thresholds.items():
        ALERT_THRESHOLD.labels(name=name).set(float(value))
    with get_ro_db() as conn:
        count, oldest = conn.execute(
            "SELECT COUNT(*), MIN(updated_at) FROM thread_checkpoints WHERE status = 'interrupt_required'"
        ).fetchone()
    PENDING_APPROVALS.set(int(count))
    age = 0.0
    if oldest:
        since = datetime.fromisoformat(str(oldest))
        since = since if since.tzinfo else since.replace(tzinfo=timezone.utc)
        age = max(0.0, (utc_now() - since).total_seconds())
    OLDEST_PENDING_APPROVAL.set(age)
