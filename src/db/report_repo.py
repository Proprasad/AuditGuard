"""
Write-scoped repository for the human-entered parts of the disposition report: investigation reassignments and STR
filing records. Both are append-only (a correction adds a row that supersedes the previous one; nothing is
overwritten) and every write adds an `audit_logs` row in the same transaction.

Connections come from `get_scoped_db`, whose SQL authorizer denies writes outside these three tables and all DDL.
Validation of the business rules lives in `src/reporting/records.py`; this module only persists.
"""

from __future__ import annotations

from typing import Any, Optional

from src.core.canonical import dumps_json
from src.db.database import get_ro_db, get_scoped_db, init_db, utc_now_iso

REPORT_WRITE_TABLES = frozenset({"investigation_assignments", "str_filings", "audit_logs"})
ASSIGNMENT_EVENT = "investigation_reassigned"
FILING_EVENT = "str_filing_recorded"
FILING_CORRECTION_EVENT = "str_filing_corrected"


def known_user(username: str) -> bool:
    init_db()
    with get_ro_db() as conn:
        return conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is not None


def record_assignment(
    thread_id: str, assignee: str, previous: Optional[str], assigned_by: str, reason: str
) -> dict[str, Any]:
    init_db()
    now = utc_now_iso()
    with get_scoped_db(REPORT_WRITE_TABLES) as conn:
        cur = conn.execute(
            "INSERT INTO investigation_assignments (thread_id, assignee, previous_assignee, assigned_by, reason, "
            "assigned_at) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, assignee, previous, assigned_by, reason, now),
        )
        details = {"from": previous, "to": assignee, "reason": reason}
        conn.execute(
            "INSERT INTO audit_logs (case_id, thread_id, event_type, actor, payload_hash, details_json, created_at) "
            "VALUES (NULL, ?, ?, ?, NULL, ?, ?)",
            (thread_id, ASSIGNMENT_EVENT, assigned_by, dumps_json(details), now),
        )
    return {"assignment_id": int(cur.lastrowid or 0), "thread_id": thread_id, "assignee": assignee,
            "previous_assignee": previous, "assigned_by": assigned_by, "reason": reason, "assigned_at": now}


def latest_filing_id(case_id: str) -> Optional[int]:
    init_db()
    with get_ro_db() as conn:
        row = conn.execute(
            "SELECT filing_id FROM str_filings WHERE case_id = ? ORDER BY filing_id DESC LIMIT 1", (case_id,)
        ).fetchone()
    return int(row[0]) if row else None


def record_filing(case_id: str, thread_id: str, filing: dict[str, Any], recorded_by: str) -> dict[str, Any]:
    """Append one STR filing record (a correction supersedes, never overwrites, the previous one)."""
    init_db()
    now = utc_now_iso()
    with get_scoped_db(REPORT_WRITE_TABLES) as conn:
        prev = conn.execute(
            "SELECT filing_id FROM str_filings WHERE case_id = ? ORDER BY filing_id DESC LIMIT 1", (case_id,)
        ).fetchone()
        supersedes = int(prev[0]) if prev else None
        cur = conn.execute(
            "INSERT INTO str_filings (case_id, filed, filing_reference, filed_on, regulatory_category, "
            "category_reason, not_filed_reason, recorded_by, recorded_at, supersedes_filing_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (case_id, filing["filed"], filing.get("filing_reference"), filing.get("filed_on"),
             filing.get("regulatory_category"), filing.get("category_reason"), filing.get("not_filed_reason"),
             recorded_by, now, supersedes),
        )
        filing_id = int(cur.lastrowid or 0)
        event = FILING_CORRECTION_EVENT if supersedes else FILING_EVENT
        conn.execute(
            "INSERT INTO audit_logs (case_id, thread_id, event_type, actor, payload_hash, details_json, created_at) "
            "VALUES (?, ?, ?, ?, NULL, ?, ?)",
            (case_id, thread_id, event, recorded_by,
             dumps_json({**filing, "filing_id": filing_id, "supersedes_filing_id": supersedes}), now),
        )
    return {**filing, "filing_id": filing_id, "case_id": case_id, "recorded_by": recorded_by, "recorded_at": now,
            "supersedes_filing_id": supersedes}
