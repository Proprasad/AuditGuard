"""
Prometheus metrics of the agent layer (audit AG-09, audit area 6). HTTP-level metrics stay in `src/api/metrics.py`.

**Labels are bounded**: servers, tools, graph nodes, configured models, agent roles, modes and fixed reason codes. No
case, thread, alert or customer id is ever a label; one case is followed in Loki (JSON field `thread_id`) and in its
trace. Most values are written from finished trace spans by `src/observability/case_metrics.py`, so the panels, the
traces and the `BudgetLedger` agree by construction.
"""

from __future__ import annotations

from prometheus_client import Counter, Histogram

# Buckets cover the slow local models (a single Qwen3.5-9B turn can take more than a minute).
LLM_BUCKETS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 45, 60, 90, 120, 180, 300)
TOOL_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30)
RUN_BUCKETS = (0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 30, 45, 60, 90, 120, 180, 300, 600, 1200, 1800)
COST_BUCKETS = (0.0, 0.001, 0.005, 0.01, 0.02, 0.04, 0.06, 0.08, 0.1, 0.125, 0.15, 0.2, 0.5, 1)

# ── LLM ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
LLM_CALLS_TOTAL = Counter("auditguard_llm_calls_total", "LLM chat calls", ["model", "mode", "status"])
LLM_LATENCY = Histogram(
    "auditguard_llm_latency_seconds", "LLM chat call latency", ["model", "role"], buckets=LLM_BUCKETS
)
LLM_TOKENS_TOTAL = Counter(
    "auditguard_llm_tokens_total", "LLM tokens (`direction`: prompt | completion)", ["model", "role", "direction"]
)
LLM_COST_USD_TOTAL = Counter(
    "auditguard_llm_cost_usd_total",
    "LLM cost in USD from the BudgetLedger price table (`mode` is the investigation mode; local models cost 0)",
    ["model", "role", "mode"],
)
LLM_ERRORS_TOTAL = Counter(
    "auditguard_llm_errors_total",
    "Failed or unusable LLM answers: timeout, rate_limit, unavailable, http_error, invalid_json, schema_failure, "
    "truncated, cassette_miss, other",
    ["model", "reason"],
)

# ── Tools ───────────────────────────────────────────────────────────────────────────────────────────────────────────
MCP_TOOL_CALLS_TOTAL = Counter(
    "auditguard_mcp_tool_calls_total",
    "MCP tool calls by outcome (`ok` or the error code)",
    ["server", "tool", "status"],
)
TOOL_LATENCY = Histogram(
    "auditguard_tool_latency_seconds", "MCP tool call latency", ["server", "tool"], buckets=TOOL_BUCKETS
)
TOOL_ERRORS_TOTAL = Counter(
    "auditguard_tool_errors_total",
    "Agent tool calls that returned no result: mcp_down, timeout, tool_error, invalid_args (failures) and "
    "hook_denied, budget (refused before the tool ran)",
    ["server", "tool", "reason"],
)

# ── Retrieval (recorded where compliance-kb runs; that server exposes its own /metrics) ───────────────────────────────
RETRIEVAL_BACKEND_TOTAL = Counter(
    "auditguard_retrieval_backend_total",
    "compliance-kb searches by the component that served them (labelled fallbacks when [rag]/Qdrant are missing)",
    ["component", "backend"],
)
RETRIEVAL_LATENCY = Histogram(
    "auditguard_retrieval_latency_seconds", "Regulatory search latency by ranking backend", ["backend"],
    buckets=TOOL_BUCKETS,
)

# ── Safety controls ─────────────────────────────────────────────────────────────────────────────────────────────────
GUARDRAIL_EVENTS_TOTAL = Counter(
    "auditguard_guardrail_events_total",
    "Guardrail decisions by layer (rbac, bounds, budget, approval, injection, pii, input, output, disposition)",
    ["layer", "decision"],
)
VERIFIER_CHECKS_TOTAL = Counter(
    "auditguard_verifier_checks_total", "Deterministic worksheet checks", ["check", "status"]
)
APPROVALS_TOTAL = Counter(
    "auditguard_approvals_total",
    "Human gate actions (approve, reject, edit; `<action>_refused` when denied)",
    ["action"],
)

# ── Investigations ──────────────────────────────────────────────────────────────────────────────────────────────────
INVESTIGATIONS_TOTAL = Counter(
    "auditguard_investigations_total",
    "Investigation runs (`outcome`: completed, failed, timed_out, budget_exhausted, offline_fallback)",
    ["mode", "disposition", "outcome"],
)
INVESTIGATION_LATENCY = Histogram(
    "auditguard_investigation_latency_seconds", "Run latency up to the human gate", ["mode"], buckets=RUN_BUCKETS
)
CASE_COST_USD = Histogram("auditguard_case_cost_usd", "LLM cost of one case in USD", ["mode"], buckets=COST_BUCKETS)
REPLANS_TOTAL = Counter("auditguard_replans_total", "Replans used", ["mode"])
CRITIQUE_RETRIES_TOTAL = Counter("auditguard_critique_retries_total", "Critic / finish repair loops used", ["mode"])
GRAPH_NODE_RUNS_TOTAL = Counter("auditguard_graph_node_runs_total", "Graph node runs", ["mode", "node", "status"])
GRAPH_TRANSITIONS_TOTAL = Counter(
    "auditguard_graph_transitions_total", "Graph node-to-node transitions", ["mode", "source", "target"]
)

TRACE_EXPORT_ERRORS_TOTAL = Counter(
    "auditguard_trace_export_errors_total", "Spans the trace exporter failed to deliver (runs continue)", ["exporter"]
)

# `increase()` cannot see a series that appears with its first event: start the ones an alert watches at 0.
RETRIEVAL_BACKEND_TOTAL.labels(component="reranker", backend="weighted-fallback")
RETRIEVAL_BACKEND_TOTAL.labels(component="vector_store", backend="numpy-fallback")
for _layer, _decision in (("rbac", "denied"), ("bounds", "denied"), ("budget", "denied"), ("approval", "denied"),
                          ("injection", "withheld"), ("input", "blocked"), ("output", "blocked")):
    GUARDRAIL_EVENTS_TOTAL.labels(layer=_layer, decision=_decision)
