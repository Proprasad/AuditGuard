"""Investigation lifecycle, SSE stream, human decision, export and memory-erasure routes."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from src.api.auth import Principal
from src.api.deps import (
    ANALYST,
    SENIOR,
    alert_from_db,
    api_deps,
    guard_alert_id,
    require_alert_open,
    require_thread,
)
from src.api.metrics import FIRST_SSE_EVENT
from src.api.services import approval as approval_service
from src.api.services import runner
from src.api.routes.reports import report_html_response
from src.api.services.erasure import ErasureBlocked, ErasureIncomplete, erase_customer
from src.api.services.threads import get_thread, graph_path, thread_view
from src.config import get_policy, settings
from src.db.database import list_checkpoints, read_events
from src.models import (
    Alert,
    DecisionRequest,
    DispositionWorksheet,
    InvestigateRequest,
    InvestigateResponse,
    PrepareDecisionRequest,
)
from src.observability.loki_shipper import emit_loki_log
from src.observability.metrics import APPROVALS_TOTAL
from src.observability.tracing import trace_id_for

logger = logging.getLogger("auditguard.api")
router = APIRouter()


@router.post("/api/v1/investigations", response_model=InvestigateResponse, dependencies=api_deps)
async def start_investigation(request: InvestigateRequest, principal: Principal = ANALYST) -> InvestigateResponse:
    guard_alert_id(request.alert_id)
    alert = await asyncio.to_thread(alert_from_db, request.alert_id)
    await asyncio.to_thread(require_alert_open, request.alert_id)
    thread_id = await asyncio.to_thread(runner.register_thread, alert, request.agent_mode, principal.sub)
    runner.start_background(thread_id, alert, request.agent_mode)
    return InvestigateResponse(thread_id=thread_id, alert_id=request.alert_id, status="investigation_started")


def _response_for(thread: dict[str, Any]) -> InvestigateResponse:
    state = thread["state"]
    worksheet = state.get("worksheet")
    return InvestigateResponse(
        thread_id=thread["thread_id"],
        alert_id=thread["alert_id"],
        status=thread["status"],
        payload_hash=thread.get("payload_hash"),
        worksheet=(
            DispositionWorksheet.model_validate(
                {k: v for k, v in worksheet.items() if k in DispositionWorksheet.model_fields}
            )
            if worksheet
            else None
        ),
        replan_count=state.get("replan_count", 0),
        tool_calls_used=state.get("tool_calls_used", 0),
        tool_errors=state.get("tool_error_count", 0),
        cost_usd=state.get("estimated_cost_usd", "0"),
        tokens_used=state.get("total_tokens_used", 0),
    )


@router.post("/api/v1/investigations/run", response_model=InvestigateResponse, dependencies=api_deps)
async def run_investigation_sync(request: InvestigateRequest, principal: Principal = ANALYST) -> InvestigateResponse:
    guard_alert_id(request.alert_id)
    alert = await asyncio.to_thread(alert_from_db, request.alert_id)
    await asyncio.to_thread(require_alert_open, request.alert_id)
    thread_id = await asyncio.to_thread(runner.register_thread, alert, request.agent_mode, principal.sub)
    status = await runner.run_thread(thread_id, alert, request.agent_mode)
    thread = await asyncio.to_thread(require_thread, thread_id)
    if status == "error":
        raise HTTPException(status_code=502, detail="INVESTIGATION_FAILED: see audit/event log for the correlation id")
    return _response_for(thread)


@router.post("/api/v1/investigations/{thread_id}/resume", response_model=InvestigateResponse, dependencies=api_deps)
async def resume_investigation(thread_id: str, _p: Principal = ANALYST) -> InvestigateResponse:
    thread = await asyncio.to_thread(get_thread, thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail="Checkpoint not found")
    if thread["status"] in ("committed", "rejected"):
        raise HTTPException(status_code=409, detail=f"THREAD_CLOSED: thread is {thread['status']}")
    alert = Alert(**thread["alert"])
    status = await runner.run_thread(thread_id, alert, thread["mode"], resume=True)
    if status == "error":
        raise HTTPException(status_code=502, detail="INVESTIGATION_FAILED: see audit/event log for the correlation id")
    refreshed = await asyncio.to_thread(require_thread, thread_id)
    return _response_for(refreshed)


async def _event_stream(
    thread_id: str,
    after_id: int,
    request: Request,
    *,
    can_approve: bool,
) -> AsyncGenerator[str, None]:
    """Read-only subscriber of the durable `investigation_events` log (never executes the investigation)."""
    timeouts = get_policy().timeouts
    deadline = time.monotonic() + float(timeouts.sse_stream_seconds)
    poll_s = float(timeouts.sse_poll_interval_seconds)
    last = after_id
    opened = time.monotonic()
    while time.monotonic() < deadline:
        if await request.is_disconnected():
            return
        events = await asyncio.to_thread(read_events, thread_id, last)
        for ev in events:
            if opened:
                FIRST_SSE_EVENT.observe(time.monotonic() - opened)
                opened = 0.0
            last = ev["event_id"]
            name = ev["event"]
            payload = {k: v for k, v in ev.items() if k not in ("event", "created_at")}
            if not can_approve and "approval_token" in payload:
                payload["approval_token"] = None
            payload.update({"event": name, "timestamp": ev["created_at"]})
            yield f"id: {last}\nevent: {name}\ndata: {json.dumps(payload, default=str)}\n\n"
            if name in runner.TERMINAL_EVENTS:
                return
        await asyncio.sleep(poll_s)
    yield f"event: error\ndata: {json.dumps({'event': 'error', 'message': 'stream timeout'})}\n\n"


@router.get("/api/v1/investigations/{thread_id}/stream", dependencies=api_deps)
async def stream_investigation(
    thread_id: str,
    request: Request,
    after_id: int = Query(0, ge=0),
    principal: Principal = ANALYST,
) -> StreamingResponse:
    if await asyncio.to_thread(get_thread, thread_id) is None:
        raise HTTPException(status_code=404, detail="Thread not found")
    return StreamingResponse(
        _event_stream(thread_id, after_id, request, can_approve=principal.at_least("senior_reviewer")),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/v1/investigations/{thread_id}/decision/prepare", dependencies=api_deps)
async def prepare_human_decision(
    thread_id: str,
    request: PrepareDecisionRequest | None = None,
    principal: Principal = SENIOR,
) -> dict[str, Any]:
    thread = await asyncio.to_thread(require_thread, thread_id)
    approved_hash = request.approved_hash if request else None
    try:
        return await asyncio.to_thread(approval_service.prepare_decision, thread, approved_hash, principal.sub)
    except approval_service.DecisionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "discrepancies": exc.extra},
        ) from exc


def _record_gate_action(thread_id: str, action: str, actor: str, code: str = "") -> None:
    """Count one human gate action and add it to the case's log (the durable audit entry is written by the commit)."""
    APPROVALS_TOTAL.labels(action=action).inc()
    emit_loki_log(
        stream_type="audit_trail", event="human_gate_action", level="WARNING" if code else "INFO",
        message=f"[HUMAN GATE] {action} by {actor} {code}".rstrip(),
        extra={"thread_id": thread_id, "action": action, "actor": actor, "error_code": code},
    )


@router.post("/api/v1/investigations/{thread_id}/decision", dependencies=api_deps)
async def submit_human_decision(
    thread_id: str,
    request: DecisionRequest,
    principal: Principal = ANALYST,
) -> dict[str, Any]:
    # Approve and reject both end the human gate, so both are reviewer decisions; an analyst who disagrees with the
    # draft edits it instead (audit AG2-27).
    if request.action in ("approve", "reject") and not principal.at_least("senior_reviewer"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "FORBIDDEN_ROLE",
                "message": f"senior_reviewer role required to {request.action} dispositions",
            },
        )
    thread = await asyncio.to_thread(require_thread, thread_id)
    try:
        if request.action == "edit":
            if request.edit is None:
                raise approval_service.DecisionError(422, "EMPTY_EDIT", "edit payload is required")
            result = await asyncio.to_thread(approval_service.apply_edit, thread, request.edit, principal.sub)
        elif request.action == "approve":
            result = await approval_service.approve(thread, request, principal.sub)
        else:
            result = await approval_service.reject(thread, request, principal.sub)
        _record_gate_action(thread_id, request.action, principal.sub)
        return result
    except approval_service.DecisionError as exc:
        _record_gate_action(thread_id, f"{request.action}_refused", principal.sub, exc.code)
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "discrepancies": exc.extra},
        ) from exc


@router.get("/api/v1/investigations/{thread_id}/state", dependencies=api_deps)
async def get_investigation_state(thread_id: str, principal: Principal = ANALYST) -> dict[str, Any]:
    viewer = principal.sub if principal.at_least("senior_reviewer") else None
    thread = await asyncio.to_thread(thread_view, thread_id, viewer)
    if thread is None:
        raise HTTPException(status_code=404, detail="Thread not found")
    trace_id = await asyncio.to_thread(trace_id_for, thread_id)  # joins the case to its trace (audit area 10)
    template = settings.tracing_ui_trace_url if settings.tracing_exporter == "otlp" else ""
    path = await asyncio.to_thread(graph_path, thread_id, str(thread["status"]))
    trace_url = template.format(trace_id=trace_id) if trace_id and template else ""
    return {**thread, "graph_path": path, "trace_id": trace_id, "trace_url": trace_url}


@router.get("/api/v1/investigations/{thread_id}/export", response_class=HTMLResponse, dependencies=api_deps)
async def export_investigation_report(thread_id: str, _principal: Principal = ANALYST) -> HTMLResponse:
    """Old export link: now the printable AML Investigation Disposition Report (same as `.../report.html`)."""
    return await report_html_response(thread_id)


@router.delete("/api/v1/memory/{customer_id}", dependencies=api_deps)
async def forget_customer(customer_id: str, principal: Principal = SENIOR) -> dict[str, Any]:
    try:
        result = await asyncio.to_thread(erase_customer, customer_id, principal.sub)
    except ErasureBlocked as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ERASURE_BLOCKED_ACTIVE_RUN",
                "message": "An investigation for this customer is still running; retry once it pauses or ends.",
                "threads": exc.threads,
            },
        ) from exc
    except ErasureIncomplete as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ERASURE_INCOMPLETE",
                "stage": exc.stage,
                "message": "Erasure did not finish; it is idempotent, so retry the request.",
            },
        ) from exc
    return {
        **result,
        "status": "deleted",
        "deleted_by": principal.sub,
        "message": "Customer memory deleted per retention policy",
    }


@router.get("/api/v1/investigations", dependencies=api_deps)
async def list_investigations(_p: Principal = ANALYST) -> dict[str, Any]:
    cps = await asyncio.to_thread(list_checkpoints, 50)
    return {"investigations": cps, "total": len(cps)}
