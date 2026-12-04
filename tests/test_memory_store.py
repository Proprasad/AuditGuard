"""
Audit Wave 1, area 5: long-term memory in a LangGraph store.

Acceptance: parity with the legacy SQL rows (same reads, same order), isolation between concurrent threads with
different customers, the compiled graph's injected store is the one nodes read, erasure removes every namespace of
the customer, and memory survives a restart. The policies (approval-only writes, root-customer scope, at most 3
episodes, stale label, envelope, lesson gating, freeze + sha256) are covered by the existing memory tests.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.store.memory import InMemoryStore

from src.db.database import get_db, init_db
from src.memory.backend import close_durable_stores, durable_store, memory_db_path
from src.memory.migration import migrate_legacy_rows
from src.memory.store import LongTermMemoryStore, ReflexionLesson, active_memory, memory_store


def _seed_legacy_rows() -> None:
    init_db()
    episodes = [("CUST-A", {"alert_id": f"ALT-{i}", "disposition": "close", "amount": "12.50"},
                 f"2026-11-0{i}T10:00:00+00:00") for i in (1, 2, 3)]
    with get_db() as conn:
        conn.execute("INSERT INTO entity_profiles (customer_id, profile_json, updated_at) VALUES (?, ?, ?)",
                     ("CUST-A", json.dumps({"customer_id": "CUST-A", "last_alert_id": "ALT-3"}), "2026-11-03"))
        for cust, ep, at in episodes:
            conn.execute("INSERT INTO case_episodes (customer_id, episode_json, archived_at) VALUES (?, ?, ?)",
                         (cust, json.dumps({**ep, "archived_at": at}), at))
        for lid, created in (("LES-B", "2026-11-01T00:00:00+00:00"), ("LES-A", "2026-11-01T00:00:00+00:00"),
                             ("LES-C", "2026-10-01T00:00:00+00:00")):
            conn.execute(
                "INSERT INTO reflexion_playbook (lesson_id, trigger_precondition, observed_failure, actionable_rule, "
                "status, reviewer_rationale, created_at) VALUES (?, ?, ?, ?, 'approved', '', ?)",
                (lid, "scatter gather fan out", "f", "r", created),
            )
        conn.execute("INSERT OR REPLACE INTO system_flags (flag_key, flag_value) VALUES ('playbook_frozen', 'true')")


def _legacy_reads() -> tuple[list[dict[str, Any]], list[str]]:
    with get_db() as conn:
        # The legacy reads (store.py before area 5); lesson ties are now broken by id, deterministically.
        eps = [json.loads(r[0]) for r in conn.execute(
            "SELECT episode_json FROM case_episodes WHERE customer_id = 'CUST-A' ORDER BY episode_id ASC")]
        lessons = [r[0] for r in conn.execute(
            "SELECT lesson_id FROM reflexion_playbook ORDER BY created_at ASC, lesson_id ASC")]
    return eps, lessons


def test_migration_reads_match_the_legacy_rows_and_is_idempotent(isolated_operational_db: Any) -> None:
    _seed_legacy_rows()
    close_durable_stores()
    eps, lessons = _legacy_reads()
    mem = LongTermMemoryStore(persist=True)  # first open migrates
    assert mem.get_case_episodes("CUST-A") == eps
    assert [les.lesson_id for les in mem.list_all_lessons()] == lessons == ["LES-C", "LES-A", "LES-B"]
    assert mem.is_playbook_frozen() and mem.get_entity_profile("CUST-A") == {"customer_id": "CUST-A",
                                                                             "last_alert_id": "ALT-3"}
    store, _ = durable_store()
    assert migrate_legacy_rows(store)["already_migrated"] is True
    mem.set_status_for_ablation("LES-A", "rejected")
    forced = migrate_legacy_rows(store, force=True)
    assert forced["copied"] == {"entity_profiles": 0, "case_episodes": 0, "lessons": 0, "playbook_frozen": 0}
    assert next(les for les in mem.list_all_lessons() if les.lesson_id == "LES-A").status == "rejected", \
        "the migration never overwrites what the store already holds"


def test_memory_survives_a_restart_and_reads_more_than_one_store_page(isolated_operational_db: Any) -> None:
    mem = LongTermMemoryStore(persist=True)
    for i in range(12):  # LangGraph store searches default to 10 results
        mem.save_case_episode("CUST-R", {"alert_id": f"ALT-{i}", "disposition": "close"}, human_approved=True)
    assert not mem.save_case_episode("CUST-R", {"alert_id": "X"}, human_approved=False)
    mem.add_lesson(ReflexionLesson(lesson_id="LES-1", trigger_precondition="p", observed_failure="f",
                                   actionable_rule="r"))
    mem.freeze_playbook()
    close_durable_stores()  # the process restarts: the connection is gone, the file stays
    again = LongTermMemoryStore(persist=True)
    assert [e["alert_id"] for e in again.get_case_episodes("CUST-R")] == [f"ALT-{i}" for i in range(12)]
    assert again.is_playbook_frozen() and [les.lesson_id for les in again.list_all_lessons()] == ["LES-1"]
    assert not again.add_lesson(ReflexionLesson(lesson_id="LES-2", trigger_precondition="p", observed_failure="f",
                                                actionable_rule="r")), "frozen survives the restart"


def test_forget_removes_every_namespace_of_one_customer_only(isolated_operational_db: Any) -> None:
    mem = LongTermMemoryStore(persist=True)
    for cust in ("CUST-1", "CUST-10", "CUST.dot"):
        mem.save_entity_profile(cust, {"last_alert_id": "A"})
        mem.save_case_episode(cust, {"alert_id": "A", "disposition": "close"}, human_approved=True)
    res = mem.forget_customer("CUST-1")
    assert res["profile_removed"] and res["episodes_removed"] == 1
    assert mem.get_entity_profile("CUST-1") is None and mem.get_case_episodes("CUST-1") == []
    assert mem.get_entity_profile("CUST-10") is not None and len(mem.get_case_episodes("CUST-10")) == 1
    assert len(mem.get_case_episodes("CUST.dot")) == 1, "ids with '.' are escaped into one namespace label"
    with sqlite3.connect(memory_db_path()) as conn:
        prefixes = {r[0] for r in conn.execute("SELECT prefix FROM store")}
    assert not any(p.endswith(".CUST-1") for p in prefixes)


class _S(TypedDict, total=False):
    customer: str
    seen: list[str]


def _reader_graph() -> StateGraph[_S]:
    async def read(state: _S) -> dict[str, Any]:
        await asyncio.sleep(0)  # interleave the two runs
        mem = active_memory()
        return {"seen": [str(e["alert_id"]) for e in mem.get_case_episodes(state["customer"])]}

    g: StateGraph[_S] = StateGraph(_S)
    g.add_node("read", read)
    g.add_edge(START, "read")
    g.add_edge("read", END)
    return g


async def test_concurrent_threads_read_only_their_own_customer(isolated_operational_db: Any) -> None:
    for cust in ("CUST-P", "CUST-Q"):
        memory_store.save_case_episode(cust, {"alert_id": f"{cust}-ALT", "disposition": "close"}, human_approved=True)
    graph = _reader_graph().compile(store=memory_store.backend)
    out = await asyncio.gather(*(graph.ainvoke({"customer": c}) for c in ("CUST-P", "CUST-Q", "CUST-P")))
    assert [o["seen"] for o in out] == [["CUST-P-ALT"], ["CUST-Q-ALT"], ["CUST-P-ALT"]]


async def test_nodes_read_the_store_the_graph_was_compiled_with() -> None:
    injected = InMemoryStore()
    LongTermMemoryStore(backend=injected).save_case_episode("CUST-I", {"alert_id": "ONLY-IN-INJECTED"}, True)
    out = await _reader_graph().compile(store=injected).ainvoke({"customer": "CUST-I"})
    assert out["seen"] == ["ONLY-IN-INJECTED"]
    assert active_memory() is memory_store, "outside a graph run the durable singleton is used"
