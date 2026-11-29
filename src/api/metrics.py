"""Prometheus metrics (low-cardinality labels only: mode, disposition, status)."""

from prometheus_client import Counter, Histogram

INVESTIGATIONS_TOTAL = Counter(
    "auditguard_investigations_total", "Total investigations completed to human gate", ["mode", "disposition"]
)
INVESTIGATION_DURATION = Histogram(
    "auditguard_investigation_duration_seconds", "Investigation duration in seconds", ["mode"]
)
TOOL_CALLS_TOTAL = Counter("auditguard_tool_calls_total", "Total MCP tool calls executed", ["mode"])
TOOL_ERRORS_TOTAL = Counter("auditguard_tool_errors_total", "Total MCP tool call errors recorded", ["mode"])
INVESTIGATION_ERRORS_TOTAL = Counter(
    "auditguard_errors_total", "Total failed or verification-blocked investigations", ["mode", "kind"]
)
LLM_COST_USD_TOTAL = Counter(
    "auditguard_llm_cost_usd_total", "Cumulative estimated LLM cost in USD across runs", ["mode"]
)
CITATIONS_VERIFIED = Counter("auditguard_citations_verified_total", "Total regulatory citations verified", ["status"])
