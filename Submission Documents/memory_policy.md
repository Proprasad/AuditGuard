# AuditGuard Memory Retention, Consent & Deletion Policy

## 1. Short-Term Memory
- **Mechanism:** LangGraph `InvestigationState` checkpointed per `thread_id` (`AsyncSqliteSaver` on `data/auditguard.langgraph.sqlite`).
- **Context Trimming:**
  - **Checkpointed state:** `trim_messages_with_summary()` keeps the most recent **12 messages** (`memory.short_term_window_messages`) and folds older turns into a deterministic `rolling_summary`.
  - **Live LLM context:** before every C1 and C2-specialist `chat()` call, `trim_live_context()` trims the conversation once it exceeds `memory.live_context_window_messages` (**40**).
    - The system prompt and the alert message stay pinned.
    - Tool-call pairs are never split.
    - Evicted turns become one summary message wrapped as `<untrusted_data>`, because it quotes tool output.

## 2. Long-Term Memory (LangGraph store)
- **Where:** a LangGraph `SqliteStore` in `data/auditguard.langgraph.sqlite`, the same file and volume as the checkpoint saver (`src/memory/backend.py`). Every compiled graph receives it as `store=`. Inside a run, nodes read memory through the injected store (`active_memory()`). `LongTermMemoryStore` (`src/memory/store.py`) keeps the policies below on top of the store. Unit tests use an isolated `InMemoryStore` (`LongTermMemoryStore(persist=False)`).
- **What is saved (namespaces):**
  1. `("entity_profiles", <customer>)`: synthetic customer prior alert metadata and human review summary.
  2. `("subject_history", <customer>)`: closed case episodes (disposition, reviewer identity, canonical SHA-256 payload hash), keyed by archive time.
  3. `("lessons", "playbook")`: Reflexion lessons with trigger preconditions. The frozen flag is in `("lessons", "state")`.
- **Migration:** before the store, memory lived in the SQL tables `entity_profiles`, `case_episodes`, `reflexion_playbook` (and `system_flags.playbook_frozen`). The first time a durable store opens, those rows are copied once (`src/memory/migration.py`; on demand: `python scripts/migrate_memory_store.py`).
  - The copy never changes the legacy rows.
  - It never overwrites a key the store already holds.
  - It records a marker, so it runs once per store file.
- **When saved:** Case episodes and entity profiles are written **only after human approval** (`human_approved=True`). Reflexion lessons are promoted **only after human review** and frozen prior to held-out evaluation.
- **Who reads what:**
  - **Subject history** (`src/memory/subject_history.py`): the C1 alert message and the C2 supervisor plan include up to 3 (`memory.subject_history_max_episodes`) prior **human-approved** case episodes. Rules:
    - The episodes must belong to the customer holding the alert's **root account**. Network counterparties are never included, and an earlier episode of the same alert is excluded, since it would hand the agent its own previous answer.
    - The block is labelled "may be stale … not evidence for this alert" and wrapped as `<untrusted_data source="memory:subject_history">`.
    - It is omitted entirely when `memory_enabled` is off or there is no history.
    - `entity_profiles` are written on commit but are not read by agents.
  - **Reflexion lessons** (`src/reflexion/retrieval.py`): an approved lesson is offered only when its trigger precondition shares at least `lesson_retrieval.min_overlap` (3) content words with a description of what the investigation has **observed**, capped at `lesson_retrieval.top_k` (2). In practice that is after the first graph scan: C1 gets one note after the tool turn, and the C2 supervisor sees them at the replan check.
  - **Playbook review:** only human reviewers change the playbook, via `auditguard lessons ...`. A frozen playbook carries `frozen_sha256` and is refused if edited afterwards.
- **Evaluation note:** episodes are written only by a human approval commit, which evaluation runs never perform. So E1/E3 "memory on" and "memory off" arms see the same (empty) subject history; the read path is exercised by tests and by live use.
- **Dev-only memory fixture:** `config/experiments/E3_dev_memory.yaml` seeds about half of the dev customers with one or two **synthetic** earlier episodes (`eval/memory_fixture.py`), so the two arms can differ on dev.
  - No person approved these episodes, so any result that uses them must say so.
  - Their dispositions come from a hash of the customer ID, not from the case labels.
  - Every split except dev is refused.

## 3. Correction & Deletion (Right to be Forgotten)
- `DELETE /api/v1/memory/{customer_id}` (`senior_reviewer`+ JWT required) invokes `erase_customer()`. It purges or redacts entity profiles, case episodes, customer PII, registry records, transaction memos, worksheets, cases, checkpoints, events, audit logs and LangGraph saver checkpoints.
- **Order and failure handling:** the stores cannot share one transaction, so the order is fixed and every failure is loud (audit AG-18):
  1. **LangGraph checkpoint saver first.** If this fails, nothing has changed.
  2. **LangGraph memory store next:** the customer's `entity_profiles` and `subject_history` namespaces.
  3. **Operational tables last, in one DB transaction** (including any legacy memory rows). If stage 2 or 3 fails, the earlier copies are already gone, and over-erasing the subject's own data is the safe direction.

  Any failure writes a `customer_erasure_failed` audit row (hashed customer id, stage, error type) and returns `503 ERASURE_INCOMPLETE`. Erasure is idempotent, so retrying completes it.
- **Not covered by erasure:**
  - LLM run transcripts under `runs/<run_id>/transcripts.jsonl` (local evaluation artefacts; written already redacted, see `docs/tracing.md`).
  - Exported trace spans (redacted before export; removed by the trace backend's retention).
  - Log lines already shipped to Loki (PII-redacted at source by `src/observability/redaction.py`; removed by Loki retention, not by this API).
