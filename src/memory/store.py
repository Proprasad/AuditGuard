"""
Short-term and long-term memory.
- Short-term: rolling 12-message window plus a deterministic summary, and live LLM context trimming.
- Long-term: `LongTermMemoryStore`, the memory policies over a LangGraph store (`src/memory/backend.py`):
  `SqliteStore` in the LangGraph SQLite file for the durable singleton (also passed to compiled graphs as
  `store=`), `InMemoryStore` for isolated test instances (`LongTermMemoryStore(persist=False)`).
- Forget API: `forget_customer(customer_id)` deletes the customer's profile and subject-history namespaces.
"""

from __future__ import annotations

import json
from typing import Any, Optional
import uuid

from langgraph.store.base import BaseStore
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel, ConfigDict, Field

from src.core.canonical import canonical_sha256, dumps_json
from src.db.database import utc_now_iso
from src.memory.backend import (
    NS_LESSON_STATE,
    NS_LESSONS,
    all_items,
    close_durable_stores,
    durable_store,
    profile_ns,
    subject_ns,
)
from src.memory.migration import episode_key, migrate_legacy_rows


class ReflexionLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    trigger_precondition: str
    observed_failure: str
    actionable_rule: str
    status: str = "pending"  # pending | pending_review (approval withdrawn) | approved | rejected
    reviewer_rationale: str = ""
    created_at: str = Field(default_factory=utc_now_iso)
    # Human review record (`auditguard lessons ...`); kept in the playbook JSON, the reviewed artifact.
    reviewer: str = ""
    reviewed_at: str = ""


class PlaybookIntegrityError(RuntimeError):
    """A frozen playbook's lessons do not match its recorded `frozen_sha256` (edited after freezing)."""


def playbook_sha256(lessons: list[dict[str, Any]]) -> str:
    """Canonical hash of a playbook's lessons (order-independent, every field included)."""
    return canonical_sha256(sorted(lessons, key=lambda les: str(les.get("lesson_id", ""))))


def trim_messages_with_summary(
    messages: list[dict[str, Any]],
    rolling_summary: str = "",
    window_size: int = 12,
) -> tuple[list[dict[str, Any]], str]:
    """
    Pin leading `system` messages, keep the most recent `window_size` conversational messages without
    splitting an `assistant` tool-call message from its paired `tool` response, and fold evicted messages
    into `rolling_summary`.
    """
    sys_end = 0
    while sys_end < len(messages) and messages[sys_end].get("role") == "system":
        sys_end += 1
    pinned = messages[:sys_end]
    rest = messages[sys_end:]
    budget = max(1, window_size - len(pinned))
    if len(rest) <= budget:
        return messages, rolling_summary

    cut = len(rest) - budget
    while cut > 0 and rest[cut].get("role") == "tool":
        cut -= 1
    overflow = rest[:cut]
    recent = rest[cut:]

    summary_parts = [rolling_summary] if rolling_summary else []
    for msg in overflow:
        role = msg.get("role", "unknown")
        content = str(msg.get("content", ""))[:120]
        summary_parts.append(f"[{role}] {content}")
    return [*pinned, *recent], " | ".join(summary_parts)[-2000:]


def trim_live_context(messages: list[dict[str, Any]], window: int) -> list[dict[str, Any]]:
    """
    Copy of `messages` that fits `window` for the next LLM call (audit AG-11). Pins leading `system` messages and
    the first `user` message (the alert), keeps the most recent turns without orphaning a `tool` reply (the newest
    tool batch is always kept whole, even if it alone exceeds `window`), and puts a summary of the evicted turns
    (wrapped as untrusted, since it quotes tool output) right after the pinned part.
    """
    from src.guardrails.guardrails import wrap_untrusted_data

    if len(messages) <= window:
        return messages
    head = 0
    while head < len(messages) and messages[head].get("role") == "system":
        head += 1
    if head < len(messages) and messages[head].get("role") == "user":
        head += 1
    pinned, rest = messages[:head], messages[head:]
    keep = max(1, window - len(pinned) - 1)
    cut = max(0, len(rest) - keep)
    # Move the cut back to the assistant message that owns the tool replies, never forward past them: a parallel tool
    # batch larger than the window is kept whole rather than dropped with the evidence just requested (AG2-14).
    while cut > 0 and rest[cut].get("role") == "tool":
        cut -= 1
    summary = " | ".join(f"[{m.get('role', 'unknown')}] {str(m.get('content', ''))[:120]}" for m in rest[:cut])[-2000:]
    note = {
        "role": "user",
        "content": "Earlier turns were trimmed to fit the context window. Summary of trimmed turns:\n"
        + wrap_untrusted_data(summary, "memory:trimmed_turns"),
    }
    return [*pinned, note, *rest[cut:]]


def _jsonable(value: dict[str, Any]) -> dict[str, Any]:
    """Store values as canonical JSON (Decimals become strings, exactly as the legacy SQL columns held them)."""
    out: dict[str, Any] = json.loads(dumps_json(value))
    return out


class LongTermMemoryStore:
    """
    Long-term memory policies over a LangGraph `BaseStore` (audit area 5).

    Namespaces: `("subject_history", customer)` (human-approved case episodes), `("entity_profiles", customer)` and
    `("lessons", "playbook")` (Reflexion lessons; the frozen flag is in `("lessons", "state")`).
    `persist=True` uses the durable `SqliteStore` for the current DB path (the one compiled graphs receive as
    `store=`); `persist=False` uses an isolated `InMemoryStore`; `backend=` binds the policies to a given store (for
    example the one LangGraph injects into a running node, see `active_memory`).
    """

    def __init__(self, persist: bool = False, backend: Optional[BaseStore] = None) -> None:
        self._persist = persist and backend is None
        self._scratch: Optional[BaseStore] = backend if backend is not None else (None if persist else InMemoryStore())

    @property
    def backend(self) -> BaseStore:
        """The LangGraph store holding this memory (durable stores migrate legacy SQL rows on first open)."""
        if self._scratch is not None:
            return self._scratch
        store, opened = durable_store()
        if opened:
            migrate_legacy_rows(store)
        return store

    def reset_in_memory_cache(self) -> None:
        """Drop process-level state between isolated test runs (scratch contents, open durable connections)."""
        if not self._persist and isinstance(self._scratch, InMemoryStore):
            self._scratch = InMemoryStore()
        if self._persist:
            close_durable_stores()

    # ── Entity Profiles ───────────────────────────────────────────────────────
    def save_entity_profile(self, customer_id: str, profile: dict[str, Any]) -> None:
        rec = {**profile, "customer_id": customer_id, "updated_at": utc_now_iso()}
        self.backend.put(profile_ns(customer_id), "profile", _jsonable(rec))

    def get_entity_profile(self, customer_id: str) -> Optional[dict[str, Any]]:
        item = self.backend.get(profile_ns(customer_id), "profile")
        return dict(item.value) if item is not None else None

    # ── Case Episodes (Human-Approval Gated) ──────────────────────────────────
    def save_case_episode(self, customer_id: str, episode: dict[str, Any], human_approved: bool) -> bool:
        """Writes occur ONLY after human approval."""
        if not human_approved:
            return False
        now = utc_now_iso()
        self.backend.put(subject_ns(customer_id), episode_key(now, uuid.uuid4().hex),
                         _jsonable({**episode, "archived_at": now}))
        return True

    def get_case_episodes(self, customer_id: str) -> list[dict[str, Any]]:
        """The customer's episodes, oldest first."""
        return [dict(v) for _, v in sorted(all_items(self.backend, subject_ns(customer_id)))]

    def count_case_episodes(self, customer_ids: list[str]) -> dict[str, int]:
        return {cid: len(all_items(self.backend, subject_ns(cid))) for cid in customer_ids}

    # ── Reflexion Playbook ────────────────────────────────────────────────────
    def is_playbook_frozen(self) -> bool:
        item = self.backend.get(NS_LESSON_STATE, "frozen")
        return bool(item is not None and item.value.get("frozen"))

    def freeze_playbook(self) -> None:
        self.backend.put(NS_LESSON_STATE, "frozen", {"frozen": True, "frozen_at": utc_now_iso()})

    def _put_lesson(self, lesson: ReflexionLesson) -> None:
        self.backend.put(NS_LESSONS, lesson.lesson_id, lesson.model_dump())

    def _get_lesson(self, lesson_id: str) -> Optional[ReflexionLesson]:
        item = self.backend.get(NS_LESSONS, lesson_id)
        return ReflexionLesson(**item.value) if item is not None else None

    def add_lesson(self, lesson: ReflexionLesson) -> bool:
        if self.is_playbook_frozen():
            return False
        self._put_lesson(lesson)
        return True

    def review_lesson(self, lesson_id: str, approve: bool, rationale: str = "") -> bool:
        if self.is_playbook_frozen():
            return False
        lesson = self._get_lesson(lesson_id)
        if lesson is None:
            return False
        self._put_lesson(lesson.model_copy(update={"status": "approved" if approve else "rejected",
                                                   "reviewer_rationale": rationale}))
        return True

    def set_status_for_ablation(self, lesson_id: str, status: str) -> None:
        """Evaluation-only (E3 per-lesson ablation): flip a lesson's status even when frozen, then restore it."""
        lesson = self._get_lesson(lesson_id)
        if lesson is not None:
            self._put_lesson(lesson.model_copy(update={"status": status}))

    def list_all_lessons(self) -> list[ReflexionLesson]:
        """Every lesson, oldest first (ties broken by lesson id)."""
        lessons = [ReflexionLesson(**v) for _, v in all_items(self.backend, NS_LESSONS)]
        return sorted(lessons, key=lambda les: (les.created_at, les.lesson_id))

    def load_playbook(self, path: str = "config/reflexion_playbook.json") -> int:
        """Replace the stored lessons and frozen flag with an exported playbook artifact (integrity-checked)."""
        from pathlib import Path

        p = Path(path)
        if not p.exists():
            return 0
        raw = json.loads(p.read_text(encoding="utf-8"))
        if raw.get("frozen") and raw.get("frozen_sha256") != playbook_sha256(list(raw.get("lessons", []))):
            raise PlaybookIntegrityError(f"{p}: lessons changed after freezing (frozen_sha256 mismatch); refusing")
        lessons = [ReflexionLesson(**item) for item in raw.get("lessons", [])]
        store = self.backend
        store.delete(NS_LESSON_STATE, "frozen")
        for key, _ in all_items(store, NS_LESSONS):
            store.delete(NS_LESSONS, key)
        for lesson in lessons:
            self._put_lesson(lesson)
        if raw.get("frozen"):
            self.freeze_playbook()
        return len(lessons)

    def retrieve_top_lessons(self, query: str, top_k: int = 3) -> list[ReflexionLesson]:
        approved = [les for les in self.list_all_lessons() if les.status == "approved"]
        words = set(query.lower().split())
        scored = []
        for lesson in approved:
            text = f"{lesson.trigger_precondition} {lesson.observed_failure} {lesson.actionable_rule}".lower()
            overlap = sum(1 for w in words if w in text)
            scored.append((overlap, lesson))
        scored.sort(key=lambda x: -x[0])
        return [les for _, les in scored[:top_k]]

    # ── Forget API (Section 11.1) ─────────────────────────────────────────────
    def forget_customer(self, customer_id: str) -> dict[str, Any]:
        """Delete every memory namespace of `customer_id` (profile and subject history)."""
        store = self.backend
        profile_removed = store.get(profile_ns(customer_id), "profile") is not None
        store.delete(profile_ns(customer_id), "profile")
        episodes = all_items(store, subject_ns(customer_id))
        for key, _ in episodes:
            store.delete(subject_ns(customer_id), key)
        return {
            "customer_id": customer_id,
            "profile_removed": profile_removed,
            "episodes_removed": len(episodes),
            "deleted_at": utc_now_iso(),
        }


# Durable store-backed singleton used by FastAPI, graphs and runtime agents
memory_store = LongTermMemoryStore(persist=True)


def active_memory() -> LongTermMemoryStore:
    """Memory through the store LangGraph injected into the running graph, or the durable singleton outside one."""
    from langgraph.config import get_store

    try:
        injected = get_store()
    except RuntimeError:  # not inside a graph run
        return memory_store
    if injected is None or (memory_store._scratch is None and injected is memory_store.backend):
        return memory_store
    return LongTermMemoryStore(backend=injected)
