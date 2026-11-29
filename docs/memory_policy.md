# AuditGuard v3 — Memory Retention, Consent, Correction & Deletion Policy

> **Scope:** Authoritative 1-page governance policy for short-term conversational memory and long-term cross-case persistence in `src/memory/store.py` (`LongTermMemoryStore`) and `src/api/services/erasure.py`.

---

## 1. Short-Term Memory (Within-Investigation Context)
- **Mechanism:** Every investigation executes inside a compiled LangGraph `StateGraph` (`src/agent/graph.py`) durably checkpointed per `thread_id` via `AsyncSqliteSaver` (local) or `AsyncPostgresSaver` (Docker/production).
- **Mid-Loop Context Trimming & Rolling Summarization:** Before **every** `llm_client.chat(...)` turn in `c1_single` (`src/agent/loop.py`) and `c2_multi` (`src/agent/c2_loop.py`), `prepare_chat_messages()` invokes `trim_messages_with_summary()` (`window_size = 32` messages in `config/models.yaml`):
  - Leading `system` prompt instructions remain pinned.
  - Assistant `tool_calls` messages are **never** split from their paired `tool` response messages.
  - Evicted older turns are folded into a bounded `rolling_summary` (`<= 2,000` chars) injected as `[Rolling Short-Term Summary]` and persisted in `InvestigationState.rolling_summary`.

---

## 2. Long-Term Memory (`LongTermMemoryStore` — SQLite WAL / PostgreSQL)

| Namespace / Table | Exact Fields Stored | Why Stored | When Written (Trigger & Gate) | Retention / TTL |
|---|---|---|---|---|
| **`entity_profiles`** | `customer_id`, `last_alert_id`, `last_disposition`, `reviewed_by`, `reviewed_at`, `updated_at` (zero raw PAN/Aadhaar/phone) | Gives investigators prior human-adjudicated context on repeat alerts involving the same customer without re-investigating settled history from scratch. | Written **only after** an authenticated `senior_reviewer` / `admin` commits a verified disposition at `human_gate` (`src/api/services/approval.py`). | Statutory 5-year PMLA Section 12 record window in production; immediately erasable in synthetic/dev environments. |
| **`case_episodes`** | `episode_id`, `customer_id`, `alert_id`, `disposition`, `reviewer_id`, `payload_hash`, `archived_at` | Preserves tamper-evident prior disposition episodes (`human_approved=True` enforced in `save_case_episode`; unapproved writes return `False`). | Written **only** upon cryptographic human approval (`approval_token` + SHA-256 `payload_hash` match). | Up to most recent `3` episodes injected per repeat alert; subject to Right-to-Erasure. |
| **`reflexion_playbook`** | `lesson_id`, `trigger_precondition`, `observed_failure`, `actionable_rule`, `status` (`pending` \| `approved` \| `rejected`), `reviewer_rationale`, `created_at` | Stores generalizable procedural heuristics derived strictly from sanitized `v2_dev` failure traces (zero ground-truth labels or case IDs). | Enters as `status="pending"`; promoted **only** via human `review_lesson(approve=True)` and locked via `freeze_playbook()` prior to any held-out evaluation. | Frozen across held-out runs; individual lessons can be rejected or withdrawn at review time. |

---

## 3. Read Access & Runtime Isolation (`memory_enabled` Control)
- **Who Can Read:**
  - During active investigations (`ctx.memory_enabled=True`), `retrieve_entity_memory()` resolves the root account's `customer_id` via read-only SQL (`?mode=ro`) and injects PII-free `[ENTITY_PROFILE]` / `[PRIOR_EPISODE]` notes into `InvestigationState.prior_memory_notes` and the investigator/supervisor context.
  - When `ctx.reflexion_enabled=True` and `ctx.memory_enabled=True`, `retrieve_top_lessons()` retrieves at most `top_k=3` **approved** lessons with strictly positive token overlap (`overlap > 0`); `rejected` and `pending` lessons are never exposed to agents.
  - Setting `memory_enabled=False` (used in Experiment E3 `memory_off` ablations) completely disables both `entity_profiles`/`case_episodes` and `reflexion_playbook` reads.
- **Who Can Write:** Autonomous agents have **zero** MCP tools to write to `entity_profiles`, `case_episodes`, or `reflexion_playbook`. Only post-approval service code (`approval.py`) and the dev-only Reflexion review pipeline (`src/reflexion/loop.py`) write to long-term memory.

---

## 4. Correction & Transactional Right-to-Erasure ("Forget Customer")
- **Correction:** Superseding human review decisions update `entity_profiles` via `INSERT OR REPLACE` (`save_entity_profile`) and append a newly hashed episode; flawed Reflexion lessons are marked `status="rejected"` via `review_lesson(..., approve=False)`.
- **Deletion (`DELETE /api/v1/memory/{customer_id}`):** Authenticated `senior_reviewer` / `admin` callers invoke `erase_customer(customer_id)` (`src/api/services/erasure.py`) + `memory_store.forget_customer(customer_id)`, which transactionally purges `entity_profiles`, `case_episodes`, in-memory caches, customer PII, commercial registry rows, worksheets, cases, checkpoints, events, audit logs, and LangGraph saver checkpoints for that customer.
