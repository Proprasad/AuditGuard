"""
A trace for every investigation, graph node, LLM call and tool call (audit area 10).

* **Spans are always created**, so every run has a trace id, joined to the thread by `trace_links` (operational DB).
  Export is opt-in: `TRACING_EXPORTER=otlp` sends spans over OTLP/HTTP, by default to the self-hosted Langfuse of
  `docker-compose.tracing.yml` (`LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` become the Basic-auth header).
* **Tree:** `run` (thread_id, mode, llm_mode, correlation_id) → `node` → `llm` generations and `tool` spans; each tool
  span has an `mcp` child for the transport call. Resuming a paused run (the approval gate) opens a `resume` span
  in the **same** trace, parented to the original run span.
* **Redaction before export:** every payload attribute passes `redact_payload` (secrets and personal fields masked,
  PII and account ids masked in text). Attribute size is capped.
* **Never breaks a run:** a failing exporter increments `auditguard_trace_export_errors_total` and logs a warning.
* Replay runs are traced too, tagged `replay`.

Attribute names follow the OpenTelemetry GenAI conventions plus the `langfuse.*` keys Langfuse maps to its model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from decimal import Decimal
import asyncio
import base64
import json
import logging
import threading
from typing import Any, Optional

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import NonRecordingSpan, Span, SpanContext, Status, StatusCode, TraceFlags

from src.config import settings
from src.observability.case_metrics import RUN, RunInfo, SpanMetricsProcessor, llm_error_reason, note_model
from src.observability.correlation import current_correlation_id
from src.observability.metrics import TRACE_EXPORT_ERRORS_TOTAL
from src.observability.redaction import redact_payload

logger = logging.getLogger("auditguard.tracing")
MAX_ATTR_CHARS = 16_000
_CONTROL_FLOW = {"GraphInterrupt", "NodeInterrupt", "ParentCommand", "GraphBubbleUp"}
_LOCK = threading.Lock()
_PROVIDER: Optional[TracerProvider] = None
_RETRIES: ContextVar[Optional[list[str]]] = ContextVar("auditguard_llm_retries", default=None)
_ROLE: ContextVar[str] = ContextVar("auditguard_agent_role", default="")


class CountingExporter(SpanExporter):
    """Wraps an exporter so a failure is counted and logged, never raised into the application."""

    def __init__(self, inner: SpanExporter, name: str) -> None:
        self._inner = inner
        self._name = name

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            result = self._inner.export(spans)
            detail = ""
        except Exception as exc:  # noqa: BLE001 - any exporter failure must leave the run untouched (area 10)
            result, detail = SpanExportResult.FAILURE, type(exc).__name__
        if result is not SpanExportResult.SUCCESS:
            TRACE_EXPORT_ERRORS_TOTAL.labels(exporter=self._name).inc(len(spans))
            logger.warning("trace export failed exporter=%s spans=%d %s", self._name, len(spans), detail)
        return result

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return bool(self._inner.force_flush(timeout_millis))


def _otlp_exporter() -> Optional[SpanExporter]:
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    except ImportError:
        TRACE_EXPORT_ERRORS_TOTAL.labels(exporter="otlp").inc()
        logger.warning("TRACING_EXPORTER=otlp needs the [observability] extra; spans are not exported")
        return None
    headers: dict[str, str] = {}
    pk, sk = settings.langfuse_public_key, settings.langfuse_secret_key
    if pk is not None and sk is not None:
        raw = f"{pk.get_secret_value()}:{sk.get_secret_value()}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    return OTLPSpanExporter(endpoint=settings.tracing_otlp_endpoint, headers=headers, timeout=5)


def _build(exporter: Optional[SpanExporter], name: str, *, batch: bool) -> TracerProvider:
    # Every span is recorded whatever OTEL_TRACES_SAMPLER says: the Prometheus metrics are derived from them (area 6).
    provider = TracerProvider(resource=Resource.create({"service.name": "auditguard"}), sampler=ALWAYS_ON)
    provider.add_span_processor(SpanMetricsProcessor())
    if exporter is not None:
        wrapped = CountingExporter(exporter, name)
        provider.add_span_processor(BatchSpanProcessor(wrapped) if batch else SimpleSpanProcessor(wrapped))
    return provider


def provider() -> TracerProvider:
    global _PROVIDER
    with _LOCK:
        if _PROVIDER is None:
            exporter = _otlp_exporter() if settings.tracing_exporter == "otlp" else None
            _PROVIDER = _build(exporter, "otlp", batch=True)
        return _PROVIDER


def use_exporter(exporter: Optional[SpanExporter], name: str = "custom", *, batch: bool = False) -> None:
    """Replace the exporter (tests, tools). `None` restores the configured one on next use."""
    global _PROVIDER
    with _LOCK:
        old, _PROVIDER = _PROVIDER, (_build(exporter, name, batch=batch) if exporter is not None else None)
    if old is not None:
        old.shutdown()


def flush(timeout_millis: int = 5000) -> bool:
    return provider().force_flush(timeout_millis)


def _tracer() -> trace.Tracer:
    return provider().get_tracer("auditguard")


# ── Attributes ───────────────────────────────────────────────────────────────────────────────────────────────────────
def json_attr(value: Any) -> str:
    """A redacted, size-capped JSON attribute."""
    text = json.dumps(redact_payload(value), default=str, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= MAX_ATTR_CHARS else text[:MAX_ATTR_CHARS] + "...[truncated]"


def _clean(attrs: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in attrs.items():
        if value is None:
            continue
        if isinstance(value, (bool, int, float, str)):
            out[key] = value
        elif isinstance(value, Decimal):
            out[key] = str(value)
        elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
            out[key] = list(value)
        else:
            out[key] = json_attr(value)
    return out


def current_trace_id() -> str:
    """32-hex id of the active trace, or `""` outside any span."""
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else ""


@contextmanager
def _status_on_exit(sp: Span) -> Iterator[Span]:
    try:
        yield sp
    except BaseException as exc:
        name = type(exc).__name__
        if name in _CONTROL_FLOW:
            sp.set_attribute("auditguard.status", "interrupted")
        elif isinstance(exc, asyncio.CancelledError):
            sp.set_attribute("auditguard.status", "cancelled")
        else:
            sp.record_exception(exc)
            sp.set_status(Status(StatusCode.ERROR, name))
            sp.set_attribute("auditguard.status", "error")
        raise


@contextmanager
def span(kind: str, name: str, attributes: Optional[Mapping[str, Any]] = None) -> Iterator[Span]:
    """A child span of the current one; an exception marks it `error` (a graph interrupt marks it `interrupted`)."""
    attrs = _clean({"auditguard.span_kind": kind, **(attributes or {})})
    with _tracer().start_as_current_span(
        name, attributes=attrs, record_exception=False, set_status_on_exception=False
    ) as sp, _status_on_exit(sp):
        yield sp


def event(name: str, attributes: Optional[Mapping[str, Any]] = None) -> None:
    trace.get_current_span().add_event(name, _clean(attributes or {}))


# ── Runs ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _load_link(thread_id: str) -> Optional[tuple[str, str]]:
    from src.db.database import get_db, init_db

    init_db()
    with get_db() as conn:
        row = conn.execute("SELECT trace_id, span_id FROM trace_links WHERE thread_id = ?", (thread_id,)).fetchone()
    return (str(row[0]), str(row[1])) if row else None


def _save_link(thread_id: str, trace_id: str, span_id: str) -> None:
    from src.db.database import get_db, utc_now_iso

    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO trace_links (thread_id, trace_id, span_id, created_at) VALUES (?, ?, ?, ?)",
            (thread_id, trace_id, span_id, utc_now_iso()),
        )


def trace_id_for(thread_id: str) -> str:
    """The trace id recorded for `thread_id`, or `""`."""
    link = _load_link(thread_id)
    return link[0] if link else ""


@asynccontextmanager
async def run_span(thread_id: str, mode: str, llm_mode: str, *, phase: str = "run") -> AsyncIterator[Span]:
    """The root span of one investigation; a later phase (`resume`) joins the trace the first one started."""
    link = await asyncio.to_thread(_load_link, thread_id)
    parent = None
    if link is not None:
        remote = SpanContext(int(link[0], 16), int(link[1], 16), is_remote=True,
                             trace_flags=TraceFlags(TraceFlags.SAMPLED))
        parent = trace.set_span_in_context(NonRecordingSpan(remote))
    attrs = _clean({
        "auditguard.span_kind": "run", "thread_id": thread_id, "mode": mode, "llm_mode": llm_mode,
        "correlation_id": current_correlation_id() or None, "auditguard.replay": llm_mode == "replay",
        "langfuse.session.id": thread_id, "langfuse.trace.name": f"investigation {mode}",
        "langfuse.trace.tags": [mode, llm_mode, phase],
    })
    run_token = RUN.set(RunInfo(thread_id, mode, phase))
    try:
        with _tracer().start_as_current_span(
            phase, context=parent, attributes=attrs, record_exception=False, set_status_on_exception=False
        ) as sp, _status_on_exit(sp):
            if link is None:
                ctx = sp.get_span_context()
                await asyncio.to_thread(
                    _save_link, thread_id, format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
                )
            try:
                yield sp
            except Exception as exc:
                sp.set_attribute("run.failure", "timed_out" if llm_error_reason(exc) == "timeout" else "failed")
                raise
    finally:
        RUN.reset(run_token)


# ── LLM generations ──────────────────────────────────────────────────────────────────────────────────────────────────
@contextmanager
def agent_role(role: str) -> Iterator[None]:
    """The agent making the LLM calls inside the block (several specialists share one prompt header)."""
    token = _ROLE.set(role)
    try:
        yield
    finally:
        _ROLE.reset(token)


@contextmanager
def llm_span(
    *, model: str, llm_mode: str, messages: Sequence[Mapping[str, Any]], role: str = "", prompt_version: str = "",
    temperature: Any = None, max_tokens: Optional[int] = None, seed: Optional[int] = None, tool_count: int = 0,
    call_site: str = "",
) -> Iterator[Span]:
    attrs = {
        "langfuse.observation.type": "generation", "gen_ai.operation.name": "chat", "gen_ai.request.model": model,
        "gen_ai.request.temperature": temperature, "gen_ai.request.max_tokens": max_tokens,
        "gen_ai.request.seed": seed, "agent.role": _ROLE.get() or role or None, "prompt.agent": role or None,
        "prompt.version": prompt_version or None,
        "llm.mode": llm_mode, "auditguard.replay": llm_mode == "replay", "llm.tool_count": tool_count,
        "llm.call_site": call_site or None, "langfuse.observation.input": json_attr(list(messages)),
    }
    token = _RETRIES.set([])
    try:
        with span("llm", f"llm {_ROLE.get() or role or call_site or model}", attrs) as sp:
            note_model(model)
            try:
                yield sp
            except Exception as exc:
                sp.set_attribute("llm.error_reason", llm_error_reason(exc))
                raise
    finally:
        _RETRIES.reset(token)


def note_retry(reason: str) -> None:
    """Record one retry of the LLM call in progress."""
    retries = _RETRIES.get()
    if retries is not None:
        retries.append(reason)
    event("llm.retry", {"reason": reason})


def record_llm_result(
    sp: Span, *, model: str, prompt_tokens: int, completion_tokens: int, cost_usd: Decimal, latency_s: float,
    finish_reason: str, output: Any, from_cassette: bool = False,
) -> None:
    truncated = finish_reason == "length"
    sp.set_attributes(_clean({
        "gen_ai.response.model": model, "gen_ai.usage.input_tokens": prompt_tokens,
        "gen_ai.usage.output_tokens": completion_tokens, "auditguard.cost_usd": cost_usd,
        "langfuse.observation.usage_details": json.dumps({"input": prompt_tokens, "output": completion_tokens}),
        "langfuse.observation.cost_details": f'{{"total": {cost_usd}}}',
        "llm.latency_s": round(latency_s, 6), "llm.retries": len(_RETRIES.get() or []),
        "gen_ai.response.finish_reasons": [finish_reason], "llm.truncated": truncated,
        "llm.from_cassette": from_cassette, "langfuse.observation.output": json_attr(output),
        "auditguard.status": "ok",
    }))
    if truncated:
        sp.add_event("llm.truncated", {"max_tokens_reached": True})
        sp.set_attribute("langfuse.observation.level", "WARNING")


# ── Tool calls ───────────────────────────────────────────────────────────────────────────────────────────────────────
@contextmanager
def tool_span(server: str, tool: str, role: str, params: Mapping[str, Any]) -> Iterator[Span]:
    attrs = {
        "langfuse.observation.type": "tool", "mcp.server": server, "mcp.tool": tool, "agent.role": role,
        "tool.arguments": json_attr(dict(params)), "langfuse.observation.input": json_attr(dict(params)),
    }
    with span("tool", f"tool {server}.{tool}", attrs) as sp:
        yield sp


def passage_ids(result: Mapping[str, Any]) -> list[str]:
    clauses = result.get("clauses")
    if not isinstance(clauses, list):
        return []
    return [str(c.get("clause_id")) for c in clauses if isinstance(c, Mapping) and c.get("clause_id")]


def record_tool_result(
    sp: Span, status: str, *, reason: str = "", hook_decision: str = "allowed",
    result: Optional[Mapping[str, Any]] = None,
) -> None:
    """`status`: ok | denied | budget_exceeded | error | withheld (post-hook flagged the output)."""
    attrs: dict[str, Any] = {"auditguard.status": status, "tool.hook_decision": hook_decision,
                             "tool.reason": reason or None}
    if result is not None:
        attrs["tool.result_size"] = len(json.dumps(result, default=str))
        attrs["retrieval.passage_ids"] = passage_ids(result) or None
        attrs["langfuse.observation.output"] = json_attr(dict(result))
    if status != "ok":
        attrs["langfuse.observation.level"] = "ERROR" if status == "error" else "WARNING"
        attrs["langfuse.observation.status_message"] = f"{status}: {reason}"[:300]
    if status == "error":
        sp.set_status(Status(StatusCode.ERROR, reason[:200]))
    sp.set_attributes(_clean(attrs))
