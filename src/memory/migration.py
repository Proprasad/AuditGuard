"""
One-time, idempotent copy of long-term memory from the legacy SQL tables into the LangGraph store (audit area 5).

Before the LangGraph store, memory lived in the operational DB tables `entity_profiles`, `case_episodes`,
`reflexion_playbook` and the `playbook_frozen` flag in `system_flags`. The copy:
* never deletes or edits the legacy rows (they remain until erasure or a purge removes them);
* only adds keys the store does not already hold, so state written in the store is never overwritten;
* records a marker in the store, so it runs once per store file. Later runs are no-ops.

It runs automatically when a durable store is first opened; `python scripts/migrate_memory_store.py` runs it on
demand and prints the counts.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from langgraph.store.base import BaseStore

from src.db.database import get_ro_db, init_db, utc_now_iso
from src.memory.backend import NS_LESSON_STATE, NS_LESSONS, NS_MIGRATIONS, profile_ns, subject_ns

MARKER_KEY = "legacy_sql_tables"
_LESSON_COLS = (
    "lesson_id", "trigger_precondition", "observed_failure", "actionable_rule", "status", "reviewer_rationale",
    "created_at",
)


def episode_key(archived_at: str, suffix: str) -> str:
    """Episode keys sort by archive time (ISO-8601 UTC), then by a unique suffix."""
    return f"{archived_at}|{suffix}"


def _legacy_rows(sql: str) -> list[sqlite3.Row]:
    with get_ro_db() as conn:
        try:
            return list(conn.execute(sql).fetchall())
        except sqlite3.OperationalError:  # table absent in a DB created before it existed
            return []


def _put_absent(store: BaseStore, namespace: tuple[str, ...], key: str, value: dict[str, Any]) -> int:
    if store.get(namespace, key) is not None:
        return 0
    store.put(namespace, key, value)
    return 1


def migrate_legacy_rows(store: BaseStore, *, force: bool = False) -> dict[str, Any]:
    """Copy legacy SQL memory rows into `store` once; returns the marker (with counts) recorded in the store."""
    if not force:
        done = store.get(NS_MIGRATIONS, MARKER_KEY)
        if done is not None:
            return {**done.value, "already_migrated": True}
    init_db()
    counts = {"entity_profiles": 0, "case_episodes": 0, "lessons": 0, "playbook_frozen": 0}
    for row in _legacy_rows("SELECT customer_id, profile_json FROM entity_profiles"):
        counts["entity_profiles"] += _put_absent(store, profile_ns(row[0]), "profile", json.loads(row[1]))
    for row in _legacy_rows("SELECT episode_id, customer_id, episode_json, archived_at FROM case_episodes"):
        key = episode_key(str(row[3]), f"legacy-{int(row[0]):010d}")
        counts["case_episodes"] += _put_absent(store, subject_ns(row[1]), key, json.loads(row[2]))
    cols = ", ".join(_LESSON_COLS)
    for row in _legacy_rows(f"SELECT {cols} FROM reflexion_playbook"):  # noqa: S608 (fixed column list)
        value = {c: row[i] for i, c in enumerate(_LESSON_COLS)}
        counts["lessons"] += _put_absent(store, NS_LESSONS, str(value["lesson_id"]), value)
    flags = _legacy_rows("SELECT flag_value FROM system_flags WHERE flag_key = 'playbook_frozen'")
    if flags and flags[0][0] == "true":
        counts["playbook_frozen"] = _put_absent(store, NS_LESSON_STATE, "frozen", {"frozen": True})
    marker = {"migrated_at": utc_now_iso(), "copied": counts}
    store.put(NS_MIGRATIONS, MARKER_KEY, marker)
    return {**marker, "already_migrated": False}
