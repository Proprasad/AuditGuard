"""Read-only repository queries backing Workbench navigation & analytics endpoints (zero SQL in FastAPI routes)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from src.core.canonical import to_money
from src.db.database import get_ro_db, init_db


def fetch_cases_and_worksheets(limit: int = 50) -> dict[str, Any]:
    init_db()
    with get_ro_db() as conn:
        committed = [
            dict(r)
            for r in conn.execute(
                "SELECT case_id, alert_id, worksheet_id, disposition, payload_hash, approver_id, committed_at "
                "FROM cases ORDER BY committed_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]
        worksheets = [
            dict(r)
            for r in conn.execute(
                "SELECT worksheet_id, alert_id, payload_hash, status, "
                "reviewer_id, reviewer_decision, created_at, updated_at "
                "FROM worksheets ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]
    return {"cases": committed, "worksheets": worksheets, "total_committed": len(committed)}


def fetch_customers(limit: int = 100) -> dict[str, Any]:
    init_db()
    with get_ro_db() as conn:
        rows = conn.execute(
            "SELECT c.customer_id, c.full_name, c.kyc_tier, c.occupation, "
            "c.declared_annual_income_inr, c.risk_rating, c.onboarding_date, c.kyc_notes, "
            "COALESCE(c.pep_flag, 0) AS pep_flag, COALESCE(c.sanctions_flag, 0) AS sanctions_flag, "
            "a.account_id, a.account_type, b.bank_name, "
            "cr.registry_id, cr.entity_type AS registry_type, cr.status AS registry_status, cr.registered_since, "
            "(SELECT COUNT(*) FROM case_episodes ce WHERE ce.customer_id = c.customer_id) AS episodes_count "
            "FROM customers c "
            "LEFT JOIN accounts a ON a.customer_id = c.customer_id "
            "LEFT JOIN banks b ON a.bank_id = b.bank_id "
            "LEFT JOIN commercial_registry cr ON cr.customer_id = c.customer_id "
            "ORDER BY COALESCE(c.sanctions_flag, 0) DESC, COALESCE(c.pep_flag, 0) DESC, "
            "CASE c.risk_rating WHEN 'HIGH' THEN 0 WHEN 'MEDIUM' THEN 1 ELSE 2 END, c.customer_id ASC "
            "LIMIT ?",
            (limit,),
        ).fetchall()
    customers = []
    for r in rows:
        d = dict(r)
        d["pep_flag"] = bool(d.get("pep_flag"))
        d["sanctions_flag"] = bool(d.get("sanctions_flag"))
        customers.append(d)
    return {"customers": customers, "total": len(customers)}


def fetch_analytics() -> dict[str, Any]:
    init_db()
    with get_ro_db() as conn:
        alert_counts = {
            str(r["status"]): int(r["c"])
            for r in conn.execute("SELECT status, COUNT(*) AS c FROM alerts GROUP BY status").fetchall()
        }
        rule_counts = {
            str(r["rule_triggered"]): int(r["c"])
            for r in conn.execute("SELECT rule_triggered, COUNT(*) AS c FROM alerts GROUP BY rule_triggered").fetchall()
        }
        disp_counts = {
            str(r["disposition"]): int(r["c"])
            for r in conn.execute("SELECT disposition, COUNT(*) AS c FROM cases GROUP BY disposition").fetchall()
        }
        totals = conn.execute(
            "SELECT (SELECT COUNT(*) FROM alerts) AS total_alerts, "
            "(SELECT COUNT(*) FROM alerts WHERE alert_id LIKE 'ALT-V2-%') AS golden_v2_dev_alerts, "
            "(SELECT COUNT(*) FROM alerts WHERE alert_id LIKE 'ALT-SHOW-%' "
            "OR alert_id IN ('ALT-2026-0412', 'ALT-2026-0508')) AS showcase_alerts, "
            "(SELECT COUNT(*) FROM transactions) AS total_transactions, "
            "(SELECT COUNT(*) FROM customers WHERE pep_flag = 1) AS pep_customers, "
            "(SELECT COUNT(*) FROM customers WHERE sanctions_flag = 1) AS sanctions_customers, "
            "(SELECT COUNT(*) FROM cases) AS total_committed_cases, "
            "(SELECT COUNT(*) FROM audit_logs) AS total_audit_events, "
            "(SELECT COUNT(*) FROM thread_checkpoints) AS total_threads"
        ).fetchone()
        playbook_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT lesson_id, trigger_precondition, actionable_rule, status, reviewer_rationale "
                "FROM reflexion_playbook ORDER BY lesson_id ASC"
            ).fetchall()
        ]
        volume = sum(
            (to_money(r[0]) for r in conn.execute("SELECT amount_inr FROM transactions").fetchall()),
            Decimal("0.00"),
        )
    summary = dict(totals) if totals else {}
    summary["total_tx_volume_inr"] = format(volume, "f")
    return {
        "summary": summary,
        "alerts_by_status": alert_counts,
        "alerts_by_rule": rule_counts,
        "cases_by_disposition": disp_counts,
        "reflexion_playbook": playbook_rows,
    }
