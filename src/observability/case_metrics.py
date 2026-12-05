"""
Metrics and per-case log records written from finished trace spans (audit area 6).

`SpanMetricsProcessor` is attached to every `TracerProvider`, so each LLM call, tool call, graph node and run is
counted exactly once, from the same attributes the trace exports. The API installs a `sink` that also ships one Loki
record per span and per guardrail decision, with `thread_id` as a JSON field (never a label): the "one case" dashboard
filters on it. Nothing here can raise into an investigation.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
import json
import logging
from typing import Any, Optional

import httpx
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor

from src.core.verifier import on_verification
from src.observability import metrics as m
from src.observability.redaction import redact_text

logger = logging.getLogger("auditguard.metrics")
CaseLogSink = Callable[[str, str, str, dict[str, Any]], None]  # (event, message, level, fields)
LLM_MODES = ("c1_single", "c2_multi")
FORCED_FINISH_PREFIX = "Forced finish (INSUFFICIENT_DATA): "


@dataclass
class RunInfo:
    """The investigation in progress; one mutable object per run, shared by the tasks it starts."""

    thread_id: str
    mode: str
    phase: str
    last_node: str = ""


RUN: ContextVar[Optional[RunInfo]] = ContextVar("auditguard_run", default=None)
_LAST_MODEL: ContextVar[str] = ContextVar("auditguard_last_model", default="unknown")
_SINK: Optional[CaseLogSink] = None


def set_case_log_sink(sink: Optional[CaseLogSink]) -> None:
    """Ship per-case records through `sink` (the API process uses the Loki shipper; CLI and evals ship nothing)."""
    global _SINK
    _SINK = sink


def _ship(event: str, message: str, fields: Mapping[str, Any], level: str = "INFO") -> None:
    run = RUN.get()
    if _SINK is None or run is None:
        return
    body = {k: v for k, v in fields.items() if v not in (None, "", ())}
    _SINK(event, message, level, {"thread_id": run.thread_id, "mode": run.mode, **body})


# `increase()` cannot see a series that appears with its first event: start the ones an alert watches at 0.
for _mode in LLM_MODES:
    for _disposition in ("escalate_str", "close_benign", "request_info"):
        m.INVESTIGATIONS_TOTAL.labels(mode=_mode, disposition=_disposition, outcome="offline_fallback")


# ── Label bounding ──────────────────────────────────────────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def _known_tools() -> frozenset[str]:
    from src.guardrails.hooks import AGENT_TOOL_ALLOWLIST

    return frozenset(t for tools in AGENT_TOOL_ALLOWLIST.values() for t in tools)


def tool_label(tool: str) -> str:
    """An LLM can ask for a tool that does not exist; such names share one label value."""
    return tool if tool in _known_tools() else "unknown"


# ── Classification ──────────────────────────────────────────────────────────────────────────────────────────────────
def llm_error_reason(exc: BaseException) -> str:
    """Why an LLM call failed, from the exception and its causes."""
    cur: Optional[BaseException] = exc
    while cur is not None:
        if isinstance(cur, (httpx.TimeoutException, TimeoutError)):
            return "timeout"
        if isinstance(cur, httpx.HTTPStatusError):
            return "rate_limit" if cur.response.status_code == 429 else "http_error"
        if isinstance(cur, httpx.TransportError):
            return "unavailable"
        if isinstance(cur, json.JSONDecodeError):
            return "invalid_json"
        if type(cur).__name__ == "CassetteMissError":
            return "cassette_miss"
        cur = cur.__cause__
    return "other"


_HOOK_LAYERS = {"RBAC_DENIED": "rbac", "APPROVAL_REQUIRED": "approval", "POLICY_BOUNDS_EXCEEDED": "bounds"}
_FAILURES = {"MCP_UNAVAILABLE": "mcp_down", "MCP_TIMEOUT": "timeout", "INVALID_TOOL_ARGS": "invalid_args",
             "CALC_INPUT_ERROR": "invalid_args", "FINISH_VALIDATION_ERROR": "invalid_args"}


def tool_error_reason(code: str) -> tuple[str, str]:
    """`(reason, guardrail layer)` of a tool error code; the layer is empty for a real failure."""
    if code in _HOOK_LAYERS:
        return "hook_denied", _HOOK_LAYERS[code]
    if "BUDGET" in code or code.endswith("_LIMIT_EXCEEDED"):
        return "budget", "budget"
    return _FAILURES.get(code, "tool_error"), ""


def run_outcome(mode: str, state: Any) -> str:
    """The outcome label of a run that reached the human gate (an LLM mode without its LLM is never `completed`)."""
    if state.error == "verification_failed":
        return "failed"
    if mode in LLM_MODES and state.reasoning_mode != "llm_tool_loop":
        return "offline_fallback"
    notes = [*state.degraded_evidence, *(state.worksheet.degraded_evidence if state.worksheet else [])]
    forced = next((n for n in notes if n.startswith(FORCED_FINISH_PREFIX)), "")
    if forced:
        return "budget_exhausted" if ("budget" in forced.lower() or "max_turns" in forced) else "failed"
    return "completed"


# ── Direct events (outside, or smaller than, a span) ────────────────────────────────────────────────────────────────
def record_guardrail(layer: str, decision: str, detail: str = "") -> None:
    """One guardrail decision: counted, added to the current span and shipped to the case log."""
    m.GUARDRAIL_EVENTS_TOTAL.labels(layer=layer, decision=decision).inc()
    attrs = {"layer": layer, "decision": decision, "detail": redact_text(detail)[:300]}
    trace.get_current_span().add_event("guardrail", attrs)
    _ship("guardrail", f"guardrail {layer}: {decision}", attrs, level="WARNING")


def record_tool_error(server: str, tool: str, code: str) -> None:
    """One agent tool call that produced no result; refusals by a hook are counted apart from failures."""
    reason, layer = tool_error_reason(code)
    m.TOOL_ERRORS_TOTAL.labels(server=server, tool=tool_label(tool), reason=reason).inc()
    if layer:
        record_guardrail(layer, "denied", f"{tool_label(tool)}: {code}")
    if reason == "invalid_args":
        record_llm_output_error("schema_failure")


def record_llm_output_error(reason: str) -> None:
    """The LLM answered, but its output was unusable (`invalid_json` | `schema_failure`)."""
    m.LLM_ERRORS_TOTAL.labels(model=_LAST_MODEL.get(), reason=reason).inc()
    trace.get_current_span().add_event("llm.output_error", {"reason": reason})


def record_verifier_checks(checks: Mapping[str, bool]) -> None:
    for check, passed in checks.items():
        m.VERIFIER_CHECKS_TOTAL.labels(check=check, status="passed" if passed else "failed").inc()
    failed = sorted(c for c, ok in checks.items() if not ok)
    trace.get_current_span().add_event("verifier", {"passed": not failed, "failed_checks": failed})
    _ship("verifier", f"verifier {'failed: ' + ', '.join(failed) if failed else 'passed'}",
          {"failed_checks": failed}, level="WARNING" if failed else "INFO")


on_verification(record_verifier_checks)


def note_model(model: str) -> None:
    """Remember which model the current task last called (labels `record_llm_output_error`)."""
    _LAST_MODEL.set(model)


# ── Spans ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _seconds(sp: ReadableSpan) -> float:
    return max(0.0, ((sp.end_time or 0) - (sp.start_time or 0)) / 1e9)


def _on_llm(a: Mapping[str, Any], seconds: float) -> None:
    run = RUN.get()
    model, role = str(a.get("gen_ai.request.model") or "unknown"), str(a.get("agent.role") or "none")
    ok = a.get("auditguard.status") == "ok"
    m.LLM_CALLS_TOTAL.labels(model=model, mode=str(a.get("llm.mode")), status="ok" if ok else "error").inc()
    if not ok:
        m.LLM_ERRORS_TOTAL.labels(model=model, reason=str(a.get("llm.error_reason") or "other")).inc()
    else:
        tokens_in, tokens_out = int(a["gen_ai.usage.input_tokens"]), int(a["gen_ai.usage.output_tokens"])
        m.LLM_LATENCY.labels(model=model, role=role).observe(seconds)
        m.LLM_TOKENS_TOTAL.labels(model=model, role=role, direction="prompt").inc(tokens_in)
        m.LLM_TOKENS_TOTAL.labels(model=model, role=role, direction="completion").inc(tokens_out)
        m.LLM_COST_USD_TOTAL.labels(model=model, role=role, mode=run.mode if run else "none").inc(
            float(a["auditguard.cost_usd"])  # Prometheus values are floats; budgets stay in exact Decimal
        )
        if a.get("llm.truncated"):
            m.LLM_ERRORS_TOTAL.labels(model=model, reason="truncated").inc()
    _ship("llm_call", f"llm {role} {model}", {
        "model": model, "role": role, "prompt_version": a.get("prompt.version"), "llm_mode": a.get("llm.mode"),
        "prompt_tokens": a.get("gen_ai.usage.input_tokens"), "completion_tokens": a.get("gen_ai.usage.output_tokens"),
        "cost_usd": a.get("auditguard.cost_usd"), "latency_s": round(seconds, 3), "retries": a.get("llm.retries"),
        "status": "ok" if ok else a.get("llm.error_reason") or "error", "truncated": a.get("llm.truncated"),
    }, level="INFO" if ok else "ERROR")


def _on_tool(a: Mapping[str, Any], seconds: float) -> None:
    status = str(a.get("auditguard.status") or "error")
    server, tool = str(a.get("mcp.server")), tool_label(str(a.get("mcp.tool")))
    if status in ("ok", "withheld"):
        m.GUARDRAIL_EVENTS_TOTAL.labels(layer="tool_hook", decision="allowed").inc()
    _ship("tool_call", f"tool {server}.{tool} -> {status}", {
        "server": server, "tool": tool, "role": a.get("agent.role"), "status": status, "reason": a.get("tool.reason"),
        "latency_s": round(seconds, 3),
    }, level="INFO" if status == "ok" else "WARNING")


def _on_mcp(a: Mapping[str, Any], seconds: float) -> None:
    m.TOOL_LATENCY.labels(server=str(a.get("mcp.server")), tool=tool_label(str(a.get("mcp.tool")))).observe(seconds)


def _on_node(a: Mapping[str, Any], seconds: float) -> None:
    run = RUN.get()
    node, status = str(a.get("node")), str(a.get("auditguard.status") or "error")
    mode = run.mode if run else str(a.get("mode") or "none")
    m.GRAPH_NODE_RUNS_TOTAL.labels(mode=mode, node=node, status=status).inc()
    source = ""
    if run is not None:
        source, run.last_node = run.last_node or ("START" if run.phase == "run" else ""), node
        if source:
            m.GRAPH_TRANSITIONS_TOTAL.labels(mode=mode, source=source, target=node).inc()
    _ship("graph_node", f"node {source + ' -> ' if source else ''}{node} ({status})",
          {"node": node, "previous_node": source, "status": status, "latency_s": round(seconds, 3)})


def _on_run(sp: ReadableSpan, a: Mapping[str, Any], seconds: float) -> None:
    mode = str(a.get("mode"))
    outcome = a.get("run.outcome")
    if outcome is None:
        if a.get("auditguard.status") == "error" and sp.name != "approval":
            m.INVESTIGATIONS_TOTAL.labels(
                mode=mode, disposition="none", outcome=str(a.get("run.failure") or "failed")).inc()
        return  # cancelled, already paused, or the approval phase: no new case result
    m.INVESTIGATIONS_TOTAL.labels(mode=mode, disposition=str(a["run.disposition"]), outcome=str(outcome)).inc()
    m.CASE_COST_USD.labels(mode=mode).observe(float(a["run.cost_usd"]))
    m.REPLANS_TOTAL.labels(mode=mode).inc(int(a["run.replans"]))
    m.CRITIQUE_RETRIES_TOTAL.labels(mode=mode).inc(int(a["run.critique_retries"]))
    if sp.name == "run":  # a resumed run only measures its remaining part
        m.INVESTIGATION_LATENCY.labels(mode=mode).observe(seconds)
    _ship("run", f"run finished: {outcome}", {
        k.removeprefix("run."): v for k, v in a.items() if k.startswith("run.")} | {"latency_s": round(seconds, 3)})


class SpanMetricsProcessor(SpanProcessor):
    """Updates the Prometheus metrics (and the case log) when a span ends; runs in the task that ends it."""

    def on_end(self, span: ReadableSpan) -> None:
        attrs = dict(span.attributes or {})
        seconds = _seconds(span)
        try:
            kind = attrs.get("auditguard.span_kind")
            if kind == "run":
                _on_run(span, attrs, seconds)
            else:
                handler = {"llm": _on_llm, "tool": _on_tool, "mcp": _on_mcp, "node": _on_node}.get(str(kind))
                if handler is not None:
                    handler(attrs, seconds)
        except (KeyError, TypeError, ValueError):
            logger.exception("span metrics failed for %s", span.name)


def run_attributes(mode: str, state: Any) -> dict[str, Any]:
    """Result attributes of a finished run (trace and metrics read the same values)."""
    ws = state.worksheet
    return {
        "run.outcome": run_outcome(mode, state),
        "run.disposition": ws.recommended_disposition.value if ws else "none",
        "run.cost_usd": str(state.estimated_cost_usd), "run.tokens": state.total_tokens_used,
        "run.tool_calls": state.tool_calls_used, "run.replans": state.replan_count,
        "run.critique_retries": state.critique_retries_used,
    }
