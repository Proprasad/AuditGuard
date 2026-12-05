"""
`auditguard reports export`: AML Investigation Disposition Reports from the operational DB, using the same read-only
builder as the API.

    auditguard reports export --all --format html --out runs/reports      # one report per investigation
    auditguard reports export --thread thr-abc123 --format json --out runs/reports

Writes one report file per investigation (`<thread_id>.html` / `.json`), plus `register.csv` and a `manifest.json`
listing every report's hash. Reports are confidential compliance records: keep the output out of git (`runs/` is
ignored).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Optional

import typer

reports_app = typer.Typer(name="reports", help="AML Investigation Disposition Reports (read-only export)")
_FORMAT = typer.Option("html", "--format", help="html | json | csv (csv writes only register.csv)")
_OUT = typer.Option(Path("runs/reports"), "--out", help="Output directory (keep it out of git)")
_ALL = typer.Option(False, "--all", help="Export every investigation")
_THREAD = typer.Option(None, "--thread", help="Export one investigation thread")


@reports_app.command("export")
def export(fmt: str = _FORMAT, out: Path = _OUT, all_threads: bool = _ALL, thread: Optional[str] = _THREAD) -> None:
    """Export disposition reports, the register (CSV) and a manifest of report hashes."""
    from src.reporting.builder import ReportNotFound, build_disposition_report
    from src.reporting.register import build_register, register_row, to_csv
    from src.reporting.render_html import render_report_html

    if fmt not in ("html", "json", "csv"):
        typer.echo("--format must be html, json or csv")
        raise typer.Exit(code=2)
    if all_threads == bool(thread):
        typer.echo("give exactly one of --all or --thread")
        raise typer.Exit(code=2)
    now = datetime.now(timezone.utc)
    try:
        reports = build_register(now=now) if all_threads else [build_disposition_report(str(thread), now)]
    except ReportNotFound:
        typer.echo(f"THREAD_NOT_FOUND: {thread}")
        raise typer.Exit(code=1) from None
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for r in reports:
        name = r.alert_id.thread_id
        if fmt == "html":
            (out / f"{name}.html").write_text(render_report_html(r), encoding="utf-8")
        elif fmt == "json":
            (out / f"{name}.json").write_text(r.model_dump_json(indent=2), encoding="utf-8")
        manifest.append({"thread_id": name, "alert_id": r.alert_id.alert_id, "status": r.status.value,
                         "report_hash": r.report_hash, "file": f"{name}.{fmt}" if fmt != "csv" else None})
    (out / "register.csv").write_text(to_csv([register_row(r) for r in reports]), encoding="utf-8")
    (out / "manifest.json").write_text(
        json.dumps({"generated_at": now.isoformat(), "format": fmt, "count": len(reports), "reports": manifest},
                   indent=2), encoding="utf-8")
    typer.echo(f"{len(reports)} report(s) -> {out} (register.csv, manifest.json)")
