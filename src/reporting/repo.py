"""
Read-only loading of everything one disposition report needs (`get_ro_db`: `?mode=ro` + `PRAGMA query_only`).

`load_bundle(thread_id)` returns the raw rows; `src/reporting/builder.py` turns them into a `DispositionReport`.
Erased data (the right-to-erasure marker written by `src/api/services/erasure.py`) is returned as is and detected by
`is_redacted`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Optional

from src.db.database import DbConn, get_ro_db, init_db

CORPUS_PATH = Path(__file__).resolve().parents[2] / "data" / "regulatory_corpus" / "indian_aml_corpus.jsonl"


def is_redacted(value: Any) -> bool:
    return isinstance(value, dict) and value.get("redacted") is True


def _json(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return {"unparseable": True}


@dataclass
class ThreadBundle:
    checkpoint: dict[str, Any]
    state: Any
    worksheet: Optional[dict[str, Any]] = None
    case: Optional[dict[str, Any]] = None
    alert_row: Optional[dict[str, Any]] = None
    customers: list[dict[str, Any]] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    tokens: list[dict[str, Any]] = field(default_factory=list)
    assignments: list[dict[str, Any]] = field(default_factory=list)
    filings: list[dict[str, Any]] = field(default_factory=list)


def _rows(conn: DbConn, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _one(conn: DbConn, sql: str, args: tuple[Any, ...]) -> Optional[dict[str, Any]]:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def _network_accounts(alert_row: Optional[dict[str, Any]], state: Any) -> list[str]:
    accounts: list[str] = []
    if alert_row:
        accounts.append(str(alert_row.get("seed_account_id") or ""))
        net = _json(alert_row.get("network_accounts_json"))
        if isinstance(net, list):
            accounts += [str(a) for a in net]
    if isinstance(state, dict) and isinstance(state.get("alert"), dict):
        accounts.append(str(state["alert"].get("root_account") or ""))
        accounts += [str(a) for a in state["alert"].get("network_accounts") or []]
    return sorted({a for a in accounts if a})


def _load_case_side(conn: DbConn, b: ThreadBundle, thread_id: str) -> None:
    worksheet_id = b.checkpoint.get("worksheet_id")
    if worksheet_id:
        b.worksheet = _one(conn, "SELECT * FROM worksheets WHERE worksheet_id = ?", (worksheet_id,))
    if b.worksheet is None:
        b.worksheet = _one(conn, "SELECT * FROM worksheets WHERE thread_id = ? ORDER BY revision DESC LIMIT 1",
                           (thread_id,))
    if b.worksheet is not None:
        b.case = _one(conn, "SELECT * FROM cases WHERE worksheet_id = ?", (b.worksheet["worksheet_id"],))
        b.tokens = _rows(conn, "SELECT token_id, issued_to, issued_at, expires_at, consumed_at, consumed_by "
                               "FROM approval_tokens WHERE worksheet_id = ? ORDER BY issued_at",
                         (b.worksheet["worksheet_id"],))
    if b.case is not None:
        b.filings = _rows(conn, "SELECT * FROM str_filings WHERE case_id = ? ORDER BY filing_id", (b.case["case_id"],))


def load_bundle(thread_id: str) -> Optional[ThreadBundle]:
    """All rows behind one thread's report, or None when the thread does not exist."""
    init_db()
    with get_ro_db() as conn:
        cp = _one(conn, "SELECT thread_id, alert_id, mode, current_node, status, worksheet_id, payload_hash, "
                        "state_json, updated_at FROM thread_checkpoints WHERE thread_id = ?", (thread_id,))
        if cp is None:
            return None
        b = ThreadBundle(checkpoint=cp, state=_json(cp.pop("state_json")))
        _load_case_side(conn, b, thread_id)
        b.alert_row = _one(conn, "SELECT alert_id, seed_account_id, rule_triggered, network_accounts_json, status "
                                 "FROM alerts WHERE alert_id = ?", (cp["alert_id"],))
        accounts = _network_accounts(b.alert_row, b.state)
        if accounts:
            marks = ",".join("?" for _ in accounts)
            b.customers = _rows(
                conn,
                "SELECT a.account_id, c.customer_id, c.pep_flag, c.sanctions_flag, c.kyc_tier FROM accounts a "  # noqa: S608
                f"JOIN customers c ON c.customer_id = a.customer_id WHERE a.account_id IN ({marks}) "
                "ORDER BY a.account_id",
                tuple(accounts),
            )
        case_id = b.case["case_id"] if b.case else None
        b.audit = _rows(conn, "SELECT log_id, case_id, thread_id, event_type, actor, payload_hash, details_json, "
                              "created_at FROM audit_logs WHERE thread_id = ? OR (case_id IS NOT NULL AND case_id = ?) "
                              "ORDER BY log_id", (thread_id, case_id))
        b.events = _rows(conn, "SELECT event_id, event, payload_json, created_at FROM investigation_events "
                               "WHERE thread_id = ? ORDER BY event_id", (thread_id,))
        b.assignments = _rows(conn, "SELECT * FROM investigation_assignments WHERE thread_id = ? "
                                    "ORDER BY assignment_id", (thread_id,))
    return b


def list_thread_ids() -> list[str]:
    """Every investigation thread, newest first (the register has one row per thread)."""
    init_db()
    with get_ro_db() as conn:
        return [str(r[0]) for r in conn.execute(
            "SELECT thread_id FROM thread_checkpoints ORDER BY updated_at DESC, thread_id").fetchall()]


def thread_for_case(case_id: str) -> Optional[str]:
    init_db()
    with get_ro_db() as conn:
        row = conn.execute(
            "SELECT w.thread_id FROM cases c JOIN worksheets w ON w.worksheet_id = c.worksheet_id WHERE c.case_id = ?",
            (case_id,),
        ).fetchone()
    return str(row[0]) if row and row[0] else None


def corpus_passage(passage_id: str) -> Optional[dict[str, Any]]:
    """One regulatory corpus passage (`human_verified`, `clause_number`), read from the corpus file."""
    if not CORPUS_PATH.exists():
        return None
    for line in CORPUS_PATH.read_text(encoding="utf-8").splitlines():
        if passage_id in line:
            rec = json.loads(line)
            if rec.get("passage_id") == passage_id:
                return dict(rec)
    return None
