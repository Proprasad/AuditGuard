"""
LangGraph store backends for long-term memory (audit area 5).

* Durable memory: `langgraph.store.sqlite.SqliteStore` in the LangGraph SQLite file next to the operational DB
  (`<SQLITE_DB_PATH stem>.langgraph.sqlite`, the same file and volume as the checkpoint saver). One store per resolved
  path and process, so tests that point `SQLITE_DB_PATH` at a temporary DB get their own store.
* Scratch memory (unit tests, `persist=False`): `langgraph.store.memory.InMemoryStore`.

`SqliteStore` is synchronous; `ThreadedSqliteStore` adds the async API LangGraph expects of a compiled graph's
store by running each batch in a worker thread (the store serialises access with its own lock).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from pathlib import Path
import sqlite3
import threading
from typing import Any

from langgraph.store.base import BaseStore, Op, Result
from langgraph.store.sqlite import SqliteStore

from src.db.database import get_sqlite_path

NS_SUBJECT_HISTORY = "subject_history"
NS_ENTITY_PROFILES = "entity_profiles"
NS_LESSONS = ("lessons", "playbook")
NS_LESSON_STATE = ("lessons", "state")
NS_MIGRATIONS = ("memory_meta", "migrations")

_STORES: dict[str, ThreadedSqliteStore] = {}
_STORES_LOCK = threading.Lock()


class ThreadedSqliteStore(SqliteStore):
    """`SqliteStore` with the async batch API served from a worker thread."""

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        return await asyncio.to_thread(self.batch, list(ops))


def memory_db_path() -> Path:
    """The LangGraph SQLite file (shared with the checkpoint saver, see `src.agent.graph.checkpoint_db_path`)."""
    return Path(get_sqlite_path()).with_suffix(".langgraph.sqlite")


def label(customer_id: str) -> str:
    """A namespace label for `customer_id` (LangGraph labels may not contain '.'; the escape is reversible)."""
    return customer_id.replace("%", "%25").replace(".", "%2E")


def subject_ns(customer_id: str) -> tuple[str, str]:
    return (NS_SUBJECT_HISTORY, label(customer_id))


def profile_ns(customer_id: str) -> tuple[str, str]:
    return (NS_ENTITY_PROFILES, label(customer_id))


def durable_store() -> tuple[ThreadedSqliteStore, bool]:
    """The durable store for the current DB path, and whether it was opened by this call."""
    key = str(memory_db_path().resolve())
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is not None:
            return store, False
        Path(key).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(key, check_same_thread=False, isolation_level=None, timeout=30.0)
        conn.execute("PRAGMA busy_timeout = 30000;")
        store = ThreadedSqliteStore(conn)
        store.setup()
        _STORES[key] = store
        return store, True


def close_durable_stores() -> None:
    """Close every cached durable store (tests switch DB paths between cases)."""
    with _STORES_LOCK:
        for store in _STORES.values():
            store.conn.close()
        _STORES.clear()


def all_items(store: BaseStore, namespace: tuple[str, ...], page: int = 500) -> list[tuple[str, dict[str, Any]]]:
    """Every (key, value) directly in `namespace` (store searches are paged; the default limit is 10)."""
    out: list[tuple[str, dict[str, Any]]] = []
    offset = 0
    while True:
        batch = store.search(namespace, limit=page, offset=offset)
        out.extend((it.key, it.value) for it in batch if tuple(it.namespace) == namespace)
        if len(batch) < page:
            return out
        offset += page
