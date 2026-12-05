"""
AML Investigation Disposition Report routes: per-investigation report (JSON / HTML), the register of all
investigations (JSON / CSV), and the two human-entered records (reassignment, STR filing decision).

Viewing needs `analyst`; recording a filing or reassigning needs `senior_reviewer` (or `admin`). Identity always comes
from the JWT principal, never from the request body. The report is built read-only (src/reporting/builder.py).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from src.api.auth import Principal
from src.api.deps import ANALYST, SENIOR, api_deps
from src.reporting import records
from src.reporting.builder import ReportNotFound, build_disposition_report
from src.reporting.models import DispositionReport
from src.reporting.register import build_register, page, register_row, to_csv
from src.reporting.render_html import render_report_html

router = APIRouter()
_FROM = Query(default=None, alias="from", description="investigation start date, from (YYYY-MM-DD)")
_TO = Query(default=None, alias="to", description="investigation start date, to (YYYY-MM-DD)")


def _report(thread_id: str) -> DispositionReport:
    try:
        return build_disposition_report(thread_id)
    except ReportNotFound as exc:
        raise HTTPException(status_code=404, detail="Thread not found") from exc


async def report_html_response(thread_id: str) -> HTMLResponse:
    report = await asyncio.to_thread(_report, thread_id)
    return HTMLResponse(render_report_html(report), headers={"Cache-Control": "no-store"})


@router.get("/api/v1/investigations/{thread_id}/report", response_model=DispositionReport, dependencies=api_deps)
async def get_disposition_report(thread_id: str, _p: Principal = ANALYST) -> DispositionReport:
    return await asyncio.to_thread(_report, thread_id)


@router.get("/api/v1/investigations/{thread_id}/report.html", response_class=HTMLResponse, dependencies=api_deps)
async def get_disposition_report_html(thread_id: str, _p: Principal = ANALYST) -> HTMLResponse:
    return await report_html_response(thread_id)


def _bound(day: Optional[date], end: bool) -> Optional[datetime]:
    if day is None:
        return None
    return datetime.combine(day, time.max if end else time.min, tzinfo=timezone.utc)


@router.get("/api/v1/reports", dependencies=api_deps, response_model=None)
async def list_reports(
    status: Optional[Literal["DRAFT", "DECIDED", "FINAL"]] = None,
    category: Optional[str] = Query(default=None, max_length=40),
    start: Optional[date] = _FROM,
    end: Optional[date] = _TO,
    fmt: Literal["json", "csv"] = Query(default="json", alias="format"),
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    _p: Principal = ANALYST,
) -> Any:
    """The register: one row per investigation, filtered by report status, alert category and start date."""
    reports = await asyncio.to_thread(build_register, status, category, _bound(start, False), _bound(end, True))
    rows = [register_row(r) for r in reports]
    if fmt == "csv":
        body = to_csv(rows[offset: offset + limit])
        return Response(content=body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=disposition_register.csv",
                                 "Cache-Control": "no-store", "X-Total-Count": str(len(rows))})
    return page(rows, limit, offset)


def _raise(exc: records.RecordError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})


@router.post("/api/v1/investigations/{thread_id}/assignment", dependencies=api_deps)
async def reassign_investigation(
    thread_id: str, request: records.AssignmentRequest, principal: Principal = SENIOR
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(records.reassign, thread_id, request, principal.sub)
    except records.RecordError as exc:
        raise _raise(exc) from exc


@router.post("/api/v1/cases/{case_id}/str-filing", dependencies=api_deps)
async def record_str_filing(
    case_id: str, request: records.StrFilingRequest, principal: Principal = SENIOR
) -> dict[str, Any]:
    """Record a human's STR filing decision for a committed case (AuditGuard never files anything itself)."""
    try:
        return await asyncio.to_thread(records.record_str_filing, case_id, request, principal.sub)
    except records.RecordError as exc:
        raise _raise(exc) from exc
