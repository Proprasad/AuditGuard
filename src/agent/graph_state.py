"""
LangGraph state channel, reducers, recursion bound and per-thread locks shared by every compiled AuditGuard graph.

* `merge_investigation` is the reducer for the `inv` channel: `evidence_registry` merges by key, `regulatory_clauses`
  by `clause_id`, `specialist_findings` by `task_id`, `replan_records` by `replan_id`; `degraded_evidence` /
  `regulatory_snippets` / `retrieved_lessons` union with de-duplication; `calc_log` / `tool_execution_log` are
  append-only. Tool-log entries carry a per-run `seq`, so two identical calls stay two entries (audit AG2-25);
  `calc_log` entries are keyed by `calc_id`, which already names the exact computation.
* `recursion_limit` is derived per graph from the replan budget, so the budget-gated replan loop always terminates.
* `thread_lock` serialises graph runs, gate resumes and human decisions on one thread inside this process.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any, Optional, TypedDict
import weakref

from src.core.canonical import canonical_json
from src.core.policy import PolicyConfig
from src.models import InvestigationState

logger = logging.getLogger("auditguard.graph")

DICT_MERGE_KEYS = frozenset({"evidence_registry"})
LIST_UNION_KEYS = frozenset({"degraded_evidence", "regulatory_snippets", "retrieved_lessons"})
APPEND_LOG_KEYS = frozenset({"calc_log", "tool_execution_log"})  # append-only: never drop, never duplicate
_BY_ID_KEYS = {"regulatory_clauses": "clause_id", "specialist_findings": "task_id", "replan_records": "replan_id"}
# Supersteps one investigation pass takes before the replan decision: plan/gather/hypotheses/critique (4) for the
# rule-engine graph; flow_tracer/parallel_specialists/hypotheses/critique/replan (5) for the deterministic C2 graph
# (audit AG2-20). The LLM graphs need fewer than either.
_PASS_STEPS = {"c2_multi": 5}
_DEFAULT_PASS_STEPS = 4
_GRAPH_HEADROOM = 8  # draft/verify, human_gate, commit and a gate re-entry after a failed commit

# A lock lives only while some coroutine holds or awaits it; once the last reference goes, the entry disappears, so
# no eviction can ever drop a lock that a waiter is about to acquire (audit AG2-26). The locks are process-local:
# the API runs one worker (`runner.py`), and a multi-worker deployment needs a DB advisory lock instead.
_THREAD_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def thread_lock(thread_id: str) -> asyncio.Lock:
    """The in-process lock that serialises graph runs, gate resumes and human decisions on one thread."""
    lock = _THREAD_LOCKS.get(thread_id)
    if lock is None:
        lock = asyncio.Lock()
        _THREAD_LOCKS[thread_id] = lock
    return lock


def recursion_limit(policy: PolicyConfig, mode: str = "c1_single") -> int:
    """`max_replans + 1` passes of the mode's deterministic graph, plus draft/gate/commit headroom."""
    per_pass = _PASS_STEPS.get(mode, _DEFAULT_PASS_STEPS)
    return (policy.budgets.max_replans + 1) * per_pass + _GRAPH_HEADROOM


def _merge_by_id(old: list[Any], new: list[Any], id_key: str) -> list[Any]:
    by_id = {item[id_key]: item for item in [*old, *new] if isinstance(item, dict) and item.get(id_key)}
    return list(by_id.values())


def _merge_tool_errors(old: list[Any], new: list[Any]) -> list[Any]:
    seen: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for item in [*old, *new]:
        if isinstance(item, dict):
            server, tool = str(item.get("server", "")), str(item.get("tool", ""))
            seen[(server, tool, str(item.get("error_code", "")), str(item.get("message", "")))] = item
    return list(seen.values())


def _append_unique(old: list[Any], new: list[Any]) -> list[Any]:
    """Accept a cumulative list or a delta: keep every prior entry, append only unseen ones (canonical JSON)."""
    seen, out = {canonical_json(item) for item in old}, list(old)
    for item in new:
        if (marker := canonical_json(item)) not in seen:
            seen.add(marker)
            out.append(item)
    return out


def _merge_field(old: dict[str, Any], key: str, value: Any) -> Any:
    if not isinstance(value, (dict, list)):
        return value
    prior = old.get(key)
    if key in DICT_MERGE_KEYS and isinstance(value, dict):
        return {**(prior or {}), **value}
    if not isinstance(value, list):
        return value
    if key in _BY_ID_KEYS:
        return _merge_by_id(prior or [], value, _BY_ID_KEYS[key])
    if key == "initial_fund_flow_paths":
        return prior or value
    if key == "tool_errors":
        return _merge_tool_errors(prior or [], value)
    if key in LIST_UNION_KEYS:
        return list(dict.fromkeys([*(prior or []), *value]))
    if key in APPEND_LOG_KEYS:
        return _append_unique(prior or [], value)
    return value


def merge_investigation(old: Optional[dict[str, Any]], new: Optional[dict[str, Any]]) -> dict[str, Any]:
    """LangGraph reducer for the `inv` channel (see module docstring for the per-key policy)."""
    if not old:
        return dict(new or {})
    out = dict(old)
    for key, value in (new or {}).items():
        out[key] = _merge_field(old, key, value)
    return out


class GState(TypedDict, total=False):
    inv: Annotated[dict[str, Any], merge_investigation]
    gate: dict[str, Any]


def as_state(raw: dict[str, Any]) -> InvestigationState:
    unknown = sorted(k for k in raw if k not in InvestigationState.model_fields)
    if unknown:
        logger.warning("as_state dropped keys not in InvestigationState: %s", unknown)
    return InvestigationState(**{k: v for k, v in raw.items() if k in InvestigationState.model_fields})
