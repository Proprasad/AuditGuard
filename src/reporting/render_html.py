"""
Printable HTML for one `DispositionReport` (Print / Save as PDF). Every stored value is HTML-escaped; this renderer
reads only the report model, never the DB.
"""

from __future__ import annotations

import html
from typing import Any, Optional

from src.reporting.models import DispositionReport, ReportStatus

_CSS = (
    "body{font-family:Segoe UI,Arial,sans-serif;color:#111827;max-width:960px;margin:24px auto;padding:0 24px;"
    "line-height:1.45;font-size:14px}h1{margin:8px 0 2px;color:#0f172a;font-size:1.45rem}"
    "h2{font-size:1.02rem;margin:22px 0 6px;border-bottom:1px solid #e5e7eb;padding-bottom:3px}"
    ".conf{background:#7f1d1d;color:#fff;padding:8px 12px;font-weight:600;border-radius:4px}"
    ".badge{display:inline-block;padding:2px 10px;border-radius:12px;font-weight:700;font-size:.8rem}"
    ".DRAFT{background:#fef3c7;color:#92400e}.DECIDED{background:#dbeafe;color:#1e40af}"
    ".FINAL{background:#dcfce7;color:#166534}.warn{color:#b91c1c;font-weight:600}.muted{color:#6b7280}"
    "table{width:100%;border-collapse:collapse;margin:8px 0;font-size:.86rem}"
    "th,td{border:1px solid #d1d5db;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f3f4f6}"
    "th.k{width:26%}code,.hash{font-family:Consolas,monospace;font-size:.8rem;word-break:break-all}"
    "footer{margin-top:26px;border-top:2px solid #e5e7eb;padding-top:8px;font-size:.8rem;color:#4b5563}"
    "@media print{.no-print{display:none}}"
)


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _row(key: str, value: str) -> str:
    return f"<tr><th class='k'>{_e(key)}</th><td>{value}</td></tr>"


def _list(items: list[str], empty: str = "none") -> str:
    return ", ".join(f"<code>{_e(i)}</code>" for i in items) if items else f"<span class='muted'>{_e(empty)}</span>"


def _section(num: int, title: str, rows: list[str]) -> str:
    return f"<h2>{num}. {_e(title)}</h2><table>{''.join(rows)}</table>"


def _fields_1_to_4(r: DispositionReport) -> str:
    a, t, rs, d = r.alert_id, r.alert_type, r.risk_score, r.disposition
    none = "<span class='muted'>none</span>"
    flags = ", ".join(f"{_e(f.flag)} ({_e(f.account_id)})" for f in t.screening_flags) or none
    score = f"{_e(rs.assessment_score_pct)}%: {_e(rs.assessment_label)}" if rs.assessment_score_pct else _e(
        "Not yet scored" if rs.status == "not_yet_scored" else "[REDACTED: right to erasure]")
    out = _section(1, "Alert ID", [
        _row("Alert ID", f"<strong>{_e(a.alert_id)}</strong>"), _row("Thread ID", f"<code>{_e(a.thread_id)}</code>"),
        _row("Worksheet ID", _e(a.worksheet_id or "-")), _row("Case ID", _e(a.case_id or "not committed")),
        _row("Investigation mode", _e(a.mode))])
    out += _section(2, "Alert Type", [
        _row("Category", _e(t.label) + ("" if t.mapped else " <span class='warn'>(unmapped rule)</span>")),
        _row("Triggered rule", f"<code>{_e(t.rule)}</code>"), _row("Secondary screening flags", flags)])
    out += _section(3, "Risk Score", [
        _row("Alert risk level",
             f"{_e(rs.alert_risk_level or '-')} <span class='muted'>({_e(rs.alert_risk_note)})</span>"),
        _row("Assessment score", score)])
    rows = [_row("AI recommendation", f"{_e(d.ai_recommendation or 'not recorded')} "
                 f"<span class='muted'>({_e(d.ai_recommendation_source)})</span>"),
            _row("Final recommendation", _e(d.final_recommendation or "-")),
            _row("Human decision", _e(d.human_decision or "none yet") + (f" by {_e(d.human_decision_by)}"
                                                                          if d.human_decision_by else "")),
            _row("Report outcome", f"<strong>{_e(d.outcome)}</strong>")]
    if d.draft_banner:
        rows.append(_row("Status", f"<span class='warn'>{_e(d.draft_banner)}</span>"))
    return out + _section(4, "Disposition Decision", rows)


def _fields_5_to_9(r: DispositionReport) -> str:
    ra, inv, res, sf, rc = r.rationale, r.investigator, r.resolution, r.str_filing, r.regulatory_category
    blocks = []
    for b in ra.blocks:
        who = " ".join(x for x in (f"by {b.author}" if b.author else "", f"at {b.at}" if b.at else "") if x)
        body = _e(b.text) if b.text else f"<span class='muted'>{_e(b.note or 'none')}</span>"
        blocks.append(_row(f"{b.provenance}{' (' + who + ')' if who else ''}", body))
    blocks += [_row("Verified regulatory citations",
                    _list(ra.citations)
                    + f" <span class='muted'>(verifier: {_e(ra.verification_status or '-')})</span>"),
               _row("Key evidence IDs", _list(ra.key_evidence_ids))]
    warn = "".join(f"<div class='warn'>⚠ {_e(w)}</div>" for w in inv.four_eyes_warnings)
    out = _section(5, "Decision Rationale", blocks)
    out += _section(6, "Investigator Assigned", [
        _row("Investigator", _e(inv.display) + f" <span class='muted'>({_e(inv.source)})</span>"),
        _row("Started by", _e(inv.started_by or "not recorded")), _row("Approver (reviewer)", _e(inv.approver or "-")),
        _row("Four-eyes", warn or "<span class='muted'>no conflict</span>")])
    out += _section(7, "Resolution Date", [_row(res.label, f"{_e(res.at_utc or '-')}<br/>{_e(res.at_local or '')}")])
    str_rows = [_row("SAR / STR filed", _e(sf.display))]
    if sf.timeline_passage_note:
        str_rows.append(_row("Filing timeline", _e(sf.timeline_passage_note)))
    if sf.recorded_by:
        str_rows.append(_row("Recorded by", f"{_e(sf.recorded_by)} at {_e(sf.recorded_at)} "
                                            f"({sf.history_count} record(s), corrections append)"))
    out += _section(8, "SAR / STR Filed", str_rows)
    cat = _e(rc.display) + (f": {_e(rc.description)}" if rc.description else "")
    return out + _section(9, "Regulatory Category", [_row("Reporting bucket", cat + (
        f"<br/><span class='muted'>reason: {_e(rc.reason)}</span>" if rc.reason else ""))])


def _field_10(r: DispositionReport) -> str:
    n = r.audit_notes
    rows = "".join(f"<tr><td>{_e(ev.at)}</td><td>{_e(ev.actor or '-')}</td><td>{_e(ev.event)}</td>"
                   f"<td>{_e(ev.detail)}</td><td class='hash'>{_e((ev.payload_hash or '')[:16])}</td></tr>"
                   for ev in n.timeline)
    ov = "".join(f"<li>{_e(o.kind)}: {_e(o.detail)}</li>" for o in n.overrides) or "<li class='muted'>none</li>"
    integ = (f"<p><strong>Integrity:</strong> {_e(n.integrity.display)} <span class='muted'>{_e(n.integrity.detail)}"
             f"</span><br/><span class='hash'>recomputed {_e(n.integrity.recomputed_hash or '-')}<br/>worksheet "
             f"{_e(n.integrity.worksheet_hash or '-')}<br/>case {_e(n.integrity.case_hash or '-')}</span></p>")
    gaps = (f"<p><strong>What the investigation could not see:</strong> degraded {_list(n.degraded_evidence)}; "
            f"missing {_list(n.missing_evidence)}; tool errors {n.tool_error_count}</p>")
    return ("<h2>10. Audit Notes</h2><table><thead><tr><th>Time (UTC)</th><th>Actor</th><th>Event</th><th>Detail</th>"
            f"<th>Hash</th></tr></thead><tbody>{rows}</tbody></table><h3>Overrides</h3><ul>{ov}</ul>{integ}{gaps}")


def _flags(r: DispositionReport) -> str:
    if not r.text_flags:
        return ""
    items = "".join(f"<li>{_e(f.field)}: {_e(f.check)} ({_e(f.match)})</li>" for f in r.text_flags)
    return f"<div class='warn'>Free-text screening flagged these blocks (shown unchanged):<ul>{items}</ul></div>"


def _appendix(r: DispositionReport) -> str:
    a = r.appendix
    rows = "".join(f"<tr><td>{_e(p.path_id)}</td><td>{_e(p.chain)}</td><td>{_e(p.hop_count)}</td>"
                   f"<td>INR {_e(p.outflow_inr)}</td><td>INR {_e(p.consolidated_inr)}</td>"
                   f"<td>{_e(p.retention_pct)}%</td>"
                   "</tr>" for p in a.paths) or "<tr><td colspan=6 class='muted'>No multi-hop paths</td></tr>"
    return ("<h2>Appendix: deterministic fund-flow summary (Python Decimal)</h2>"
            f"<p>Outflow INR {_e(a.total_outflow_inr or '-')} | consolidated INR {_e(a.total_consolidated_inr or '-')} "
            f"({_e(a.consolidated_pct or '-')}%) | retained INR {_e(a.total_retained_inr or '-')} "
            f"({_e(a.retained_pct or '-')}%)</p><table><thead><tr><th>Path</th><th>Account chain</th><th>Hops</th>"
            f"<th>Outflow</th><th>Consolidated</th><th>Retained</th></tr></thead><tbody>{rows}</tbody></table>"
            f"<p>Citations: {_list(r.rationale.citations)}</p>")


def render_report_html(r: DispositionReport, title_suffix: Optional[str] = None) -> str:
    status = r.status.value if isinstance(r.status, ReportStatus) else str(r.status)
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        f"<title>AML Disposition Report - {_e(r.alert_id.alert_id)}{_e(title_suffix or '')}</title>"
        f"<style>{_CSS}</style></head><body><div class='conf'>{_e(r.confidentiality)}</div>"
        "<div class='no-print' style='text-align:right;margin-top:8px'>"
        "<button onclick='window.print()'>Print / Save as PDF</button></div>"
        f"<h1>AML Investigation Disposition Report</h1><p><span class='badge {_e(status)}'>{_e(status)}</span> "
        f"<span class='muted'>report v{_e(r.report_version)}, generated {_e(r.generated_at)}</span></p>"
        f"{_flags(r)}{_fields_1_to_4(r)}{_fields_5_to_9(r)}{_field_10(r)}{_appendix(r)}"
        f"<footer>Report hash (SHA-256): <span class='hash'>{_e(r.report_hash)}</span><br/>"
        "AuditGuard never files with FIU-IND; STR filing entries are human records of filings made outside the system."
        "</footer></body></html>"
    )
