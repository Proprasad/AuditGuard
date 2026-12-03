# AuditGuard Code Quality & Workflow Assurance Report (Stage 2, post-remediation)

- **Date:** 2026-11-28
- **Commit audited:** `def59e3` on `dev-mouli` (clean tree). This follows the Stage 1 audit (`AUDIT_REPORT.md`) and remediation Waves 1–3.
- **Method:** read-only. Static checks, a manual trace of every live path, and small read-only Python probes of the guardrails. No code, configuration or tests were changed.

**Naming note.** Some components named in the audit brief do not exist under those names. The closest real components were audited instead:

| Name in the brief | What the repo actually has |
|---|---|
| `ReplanNode` | `replan` / `supervisor_replan` / `flow_replan` nodes |
| `regulatory-kb` | `compliance-kb` |
| `src/core/graph_engine.py` | `src/core/graph_math.py` plus `src/mcp_servers/graph_engine.py` |
| `src/agents/` | `src/agent/` |
| `PostgresStore` | `entity_profiles` / `case_episodes` tables |
| Langfuse | Not used; the repo uses Loki and Prometheus |

---

## 1. Executive Verdict & Scorecard

**Overall verdict: `CRITICAL FAILURES DETECTED`**

There is one invariant bypass, and both guilt-language guards miss it. The approval gate, RBAC, Decimal money maths, held-out isolation and durable resume all hold up under trace.

### Automated checks (run 2026-11-28, `.venv` Python 3.11)

| Check | Result |
|---|---|
| `ruff check src/ eval/ data/… tests/ scripts/ --select E,F,B,S,DTZ,BLE,T20,C901` | **Pass**: 0 findings |
| `mypy src/ --strict` | **Pass**: 0 errors in 97 files |
| `pytest tests/ --collect-only` | 314 tests collected (the full run earlier this session passed 314/314) |
| AST scan: functions over 80 lines in `src/` | 0 |
| Largest file in `src/` | 591 lines (`src/agent/graph.py`); none over 600 |
| Grep: hard-coded alert/account/case IDs in `src/` | 0 |
| Grep: secret literals, tracked `.env`, `TODO`/`FIXME`/`NotImplementedError` in `src/` | 0 |
| Grep: f-string SQL | Only constant identifiers (`erasure.py:87,117,145`, `database.py:193`), all marked with `noqa: S608` |
| Grep: model slugs in code | **Hit**: a hard-coded pricing table at `src/llm/cost.py:18-45` (finding AG2-11) |
| Grep: `held_out` / `challenge` in `src/`, `config/`, `data/` | Guard clauses and redaction lists only; no code path reads those splits |

### Severity counts

| CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|
| 1 | 3 | 15 | 12 |

Some items rated MEDIUM here would be HIGH under the brief's literal rubric: event-loop blocking, the soft cost cap, and the confidence float pipe. I rated them on demonstrated impact, which is small for each.

### Top 5 takeaways

1. **The guilt-language invariant can be bypassed with ordinary phrasing.** "There is no doubt the customer is guilty." passes both `check_prohibited_claims` and `apply_output_guardrails`. So do "Not a coincidence: this proves money laundering." and "…; the customer committed fraud."
2. **Boilerplate defeats one verifier check.** Every deterministic worksheet asserts "Out-of-network beneficiary bank statements" are missing. That makes the `missing_evidence_stated` check impossible to fail.
3. **Approve and reject can race.** Reject takes no thread lock and its SQL has no status guard. The result can be a committed case whose worksheet is marked `rejected`.
4. **Runs labelled "offline" can still call a live LLM.** `allow_llm` is not tied to `llm_mode`. C1/C2 runs labelled `[offline fallback … no LLM]` call OpenRouter whenever the runtime flag is on. Those calls go through a second HTTP client that bypasses the cassette store.
5. **Telemetry is partly synthetic, and C2 replans are partial.** `workflow_steps` and `agent_runs` statuses are hard-coded `completed`. A C2 replan re-runs only `flow_tracer`, so newly discovered accounts never get KYC or registry checks.

---

## 2. Workflow Assurance Matrix

### Traced call chains

- **C0:** `POST /api/v1/investigations` (`routes/investigations.py:46-52`) → `runner.register_thread` and `start_background` (`runner.py:65,383`) → `execute_mode` → `c0_fixed.run_fixed_pipeline` → `graph.run_graph` (`graph.py:507`) → `build_c0_graph`: `gather_evidence → draft → human_gate(interrupt) → commit_disposition` (`graph.py:389-399`). Each node runs through `_wrap` (`graph.py:240-250`), which applies the `merge_investigation` reducer, persists to `thread_checkpoints`, and emits events via `runner.live_callback` → `investigation_events`. Tools go through `GuardedToolbox.call` → `pre_tool_hook` (`hooks.py:139-177`) → `call_mcp_tool` (`mcp_servers/client.py:149`) → FastMCP server → `get_ro_db` / `get_scoped_db` (`database.py:265,295`). The SSE route `/stream` (`investigations.py:107-151`) only reads the event log.
- **C1 (LLM):** `select_graph` → `_resolve_llm_client` (`graph.py:413-429`) → `build_llm_c1_graph`: `agent_loop → hypothesis_evaluation → human_gate → commit` (`graph.py:432-448`). `run_c1_agent_loop` (`loop.py`) calls `LLMClient.chat` (`llm/client.py:262`) with tool messages enveloped by `llm_tool_content` (`hooks.py:264-275`).
- **C2 (LLM):** `build_llm_c2_graph`: `supervisor_plan → flow_tracer → parallel_specialists (asyncio.gather) → hypothesis_evaluation → supervisor_replan_check → [flow_replan → hypothesis_evaluation]* → reporter_critic → human_gate → commit` (`graph.py:451-471`, `c2_stages.py:486-503`).
- **Approval:** `/decision/prepare` → `prepare_decision` (`approval.py:97-124`, re-verify plus four-eyes) → `issue_approval_token`. Then `/decision` → `approve` (`approval.py:244-302`) → `resume_and_commit_gate` → `Command(resume=…)` → `_commit_disposition` → `case-actions.submit_case_disposition` → `case_repo.commit_case` (`case_repo.py:304-370`, one transaction).

### Ratings

| Dimension | C0 | C1 | C2 | Evidence |
|---|---|---|---|---|
| Genuine execution & hypothesis testing | **PASS** | **PASS** | **PARTIAL** | C0 is deterministic with no LLM (`graph.py:168-175`); its confidences come from config (`c0_fixed.py:206-251`). C1 runs a real tool-calling loop (`loop.py:429-448`) and competing-hypothesis evaluation (`graph.py:442-447`). C2 runs real specialist LLMs in parallel (`c2_stages.py:214-229`). **But** the supervisor plan falls back silently to static routing (`c2_loop.py:117-127`, AG2-12), and offline-labelled C1/C2 runs can call a live LLM (AG2-03). |
| Graph topology, reducers & cycle termination | **PASS** | **PASS** | **PARTIAL** | Every node reaches `END` or `interrupt()`. Replan edges are budget-gated (`nodes.py:308-319`, `c2_stages.py:286-293`). `recursion_limit` is set (`graph.py:147-149,492-493`). Reducers merge by key (`graph.py:82-132`). Caveats: the recursion formula underestimates the deterministic C2 pass when `max_replans ≥ 6` (AG2-20), and log dedupe collapses identical entries (AG2-25). |
| Closed-loop critique & replan feedback | **PASS** | **PASS** | **PARTIAL** | Verifier discrepancies feed the next narrative attempt (`drafting.py:155-162`). Repair is bounded on C1 `finish` (`loop.py:301-338`). Critiques become `replan_reason` and new graph params (`nodes.py:322-365`). In C2, replan never re-runs the benign or regulatory specialists (AG2-09). |
| Budgets: 15 tools / $0.15 / 3 replans / 2 critiques | **PASS** | **PARTIAL** | **PARTIAL** | Tool calls: `hooks.py:168-175`, `policy.py:418-433`. Replans: `policy.py:456-465`, `nodes.py:309`, `c2_stages.py:287`. Critiques: `drafting.py:161`, `loop.py:304,338`. The cost cap is soft in the LLM loops (AG2-10). |
| Idempotency, crash resume & MCP partial failure | **PARTIAL** | **PARTIAL** | **PARTIAL** | Double approval is safe: the `consumed_at IS NULL` + `rowcount` guard (`case_repo.py:311-319`) is tested (`test_adversarial_step6.py:145`). Resume uses `durability="sync"` and restores the ledger (`graph.py:530-545`). MCP failures come back as envelopes, never exceptions (`client.py:149-191`). Approve can race reject (AG2-02, **FAIL**), and erasure can race a running thread (AG2-15). |
| C2 specialist isolation & held-out isolation | n/a | **PASS** | **PASS** | Each role gets its own `GuardedToolbox` (`graph.py:161-163`), RBAC is checked at the execution layer (`hooks.py:27-100,147-152`), and an unknown role raises (`planning.py:69-79`). The seeder refuses `eval/` (`seeder.py:140-152`). Eval overlays are a per-task `ContextVar` with labels stripped (`bank_records.py:43-95`). |

---

## 3. Non-Negotiable Architectural Invariants (2 PASS / 2 PARTIAL / 1 FAIL)

| # | Invariant | Verdict | Live wiring proof | Edge cases / bypass analysis |
|---|---|---|---|---|
| 1 | Zero LLM arithmetic (Decimal purity) | **PARTIAL** | `to_decimal` rejects floats (`canonical.py:39-56`). `Money`/`Ratio`/`Usd` types (`canonical.py:91-110`). Path maths and retention are recomputed against the registry with zero tolerance (`verifier.py:193-232`). `calc` is a Decimal tool. | Money is never a float. **Confidence** goes through `float` in `nodes.py:406`, `c0_fixed.py:215-251`, `tool_schemas.py:377` and the `drafting.py` signatures (AG2-16). Routing compares `float(retention_pct)` (`gathering.py:48,55`). Two pricing sources give different USD for the same call (AG2-11). Prose amounts are only checked for set membership (AG2-13). |
| 2 | Cryptographic human gate | **PASS** | `submit_case_disposition` is reachable only from `_commit_disposition` after `interrupt()` resumes (`graph.py:284-337`), and `pre_tool_hook` denies it without `has_human_approval_token` (`hooks.py:154-159`). The HMAC covers `(sha, reviewer, nonce)` (`case_repo.py:38-44`). The token is compared with `compare_digest` against the signature and the stored digest (`case_repo.py:293-297`), consumed atomically (`case_repo.py:311-319`), bound to the hash (`case_repo.py:287-288`), and superseded by any edit (`case_repo.py:205-211`). Four-eyes is enforced in both the API and the repo (`approval.py:87-94`, `case_repo.py:298-300`). The TTL comes from config (`case_repo.py:25`). | A 1-INR or single-field change alters the canonical SHA, giving `TOKEN_INVALIDATED_BY_EDIT` (tested in `test_approval_invalidation.py:20`). Gaps: the **plaintext token persists in LangGraph checkpoint history** (AG2-07); reject is not serialised with approve (AG2-02); the token's `thread_id` is not compared at commit (AG2-24). |
| 3 | Untrusted data delimiting | **PASS** | Deny-by-default envelope on every non-internal tool result (`hooks.py:120,264-275`). `html.escape` of `&<>` plus a sanitised `source` attribute (`guardrails.py:198-201`). Field-level wrappers are flattened before the single envelope, so values are escaped once (`hooks.py:253-261`). Injection screening of every external string (`hooks.py:211-239`). Subject history and trimmed-turn summaries are wrapped (`subject_history.py:52-59`, `store.py:100-104`). | Breakout through an embedded `</untrusted_data>` is impossible because `<` is escaped (covered by `test_untrusted_envelope.py`). Minor unwrapped inputs: the narrative-LLM evidence JSON (`llm_client.py:372`; structured fields only) and alert `rule_name` in user prompts (`prompts.py:88-103`, `c2_loop.py:97-100`) (AG2-18, AG2-19). |
| 4 | Output guardrails & evidence grounding | **FAIL** | `verify_worksheet` checks guilt and tipping-off language, citations, evidence IDs, ownership, both hypotheses and missing evidence (`verifier.py:448-521`). It re-runs at prepare and approve (`approval.py:103,251`) and server-side at draft (`case_actions.py:89-126`). | **Bypass:** the negation guard treats "no doubt", "not a coincidence" and any earlier negation in a `;`-joined clause as negating the guilt phrase (`verifier_patterns.py:145-169`). "constitute money laundering" is not covered at all. The output guardrail has the same holes (AG2-01). Hard-coded missing-evidence text makes `missing_evidence_stated` impossible to fail (AG2-04). Prose numbers are "grounded" if they match any figure anywhere in the registry, and citation relevance passes when the category is unknown (`verifier.py:162-182,325`) (AG2-13). |
| 5 | Durable checkpointing, trimming & erasure | **PARTIAL** | `AsyncPostgresSaver` when `USE_POSTGRES=true`, otherwise `AsyncSqliteSaver`; never `MemorySaver` (`graph.py:199-219`). Resume works mid-node (`graph.py:530-541`). Trimming pins system messages and the alert and never orphans a `tool` reply (`store.py:46-105`). Erasure purges the saver first, then one operational transaction (`erasure.py:187-218`). | Default local mode is SQLite. There is no `PostgresStore`: memory lives in relational tables. Trimming can drop the newest assistant tool-call batch when a parallel batch exceeds the window (AG2-14). Erasure does not stop running threads, which re-persist state (AG2-15). Postgres "read-only" sessions are not actually read-only (AG2-05). |

---

## 4. Code Quality, Architecture & Security Findings

| ID | Severity | Category | File:Line | Exact defect | Concrete fix |
|---|---|---|---|---|---|
| AG2-01 | **CRITICAL** | Security | `src/core/verifier_patterns.py:145-169`; `src/guardrails/guardrails.py` (`apply_output_guardrails`) | The negation guard suppresses real guilt claims. Probed read-only: "There is no doubt the customer is guilty.", "Not a coincidence: this proves money laundering.", "No evidence of fraud was found; the customer committed fraud." and "The transfers constitute money laundering." all return clean from **both** guards. The `PROHIBITED_PHRASES` loop uses `norm.find`, so only the first occurrence is checked. | Restrict negation to a small window immediately before the predicate (e.g. "not/never/no" within 3 tokens) and add an allow-list for double negatives ("no doubt", "not a coincidence", "undeniably"). Split clauses on `;`. Add "constitute(s) money laundering", "amounts to laundering" and "is laundering" families. Iterate every occurrence with `finditer`. Add the four probe strings as regression tests. |
| AG2-02 | **HIGH** | DB / Concurrency | `src/api/services/approval.py:313-319`; `src/db/case_repo.py:424-431`; `src/api/routes/investigations.py:169-187` | Reject runs `_require_open`, then `mark_rejected`, with no per-thread lock and no `AND status='pending_review'` guard. A senior reviewer's approve that commits between those two steps ends as a `cases` row plus a worksheet marked `rejected`, and the checkpoint status flips depending on write order. | Add `AND status = 'pending_review'` to the reject `UPDATE` and check `rowcount == 1`, raising `ALREADY_COMMITTED` otherwise. Run reject under `_lock_for_thread` the same way approve does. Add a concurrent approve-vs-reject test. |
| AG2-03 | **HIGH** | Architecture | `src/agent/graph.py:413-429,485-489`; `src/agent/planning.py:57,269`; `src/agent/nodes.py:176,266`; `src/agent/drafting.py:120-135`; `src/agent/llm_client.py:150-160` | With `llm_mode="offline"` (CLI `--llm offline`, resume of a deterministic thread `graph.py:519-523`, gate resume `graph.py:562`), C1/C2 build the deterministic graph labelled `[offline fallback …, no LLM]`. `allow_llm` stays `True`, so `plan_node`, `hypothesis_node`, `critique_node` and the narrative still call OpenRouter whenever the DB flag is on and a key exists. Those calls go through raw `httpx`, bypassing the `LLMClient` cassette store, so the label is false and replay determinism breaks. | In `make_context`, set `allow_llm=False` whenever the resolved LLM mode is `offline` or `_resolve_llm_client` returns `None`. Route all LLM calls through one `LLMClientProtocol` instance on `ctx`. Assert in tests that offline-labelled runs make zero HTTP calls. |
| AG2-04 | **HIGH** | Security / grounding | `src/agent/nodes.py:499`; `src/agent/c0_fixed.py:324`; `src/agent/drafting.py:45,75`; `src/core/verifier.py:45-54,428-436` | Every deterministic rationale ends with "Missing evidence: Out-of-network beneficiary bank statements.", and `missing_evidence` defaults to the same claim. This is an ungrounded factual assertion, and it makes `missing_evidence_stated` impossible to fail, because "out-of-network" is itself one of the `_MISSING_CUES`. | Build missing-evidence items only from `detect_missing_data` output (`corroboration.py`). Use an explicit "none identified" when the list is empty, and require the check to see either a non-empty list or that explicit statement. Remove the boilerplate sentence and `DEFAULT_MISSING_EVIDENCE`. |
| AG2-05 | MEDIUM | DB | `src/db/postgres_backend.py:226-237` | `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY` runs after `SET statement_timeout` has already opened a transaction (psycopg is not autocommit by default), and `get_ro_db` never commits. Every read-only session therefore runs in a **read-write** transaction; only the regex guard and `SET ROLE` protect it. If the `auditguard_ro` / `auditguard_case_writer` roles are absent, the connection silently runs as the owner. | Use `conn.read_only = True` (psycopg3) before the first statement, or `SET TRANSACTION READ ONLY` as the first statement of each transaction. Fail closed (raise) in non-dev environments when the restricted roles are missing. |
| AG2-06 | MEDIUM | DB | `src/db/postgres_backend.py:283-296` | `close()` swallows `psycopg.Error` during `RESET ROLE` / session reset and then returns the connection to the pool. The next borrower may inherit `auditguard_ro`, the writer role, or a read-only session. | On a reset failure, call `self._conn.close()` before `putconn` so the pool discards it, or use the pool's `reset`/`check` callbacks. |
| AG2-07 | MEDIUM | Security | `src/agent/graph.py:269-281,300`; `src/db/case_repo.py:47-49` | `_human_gate` writes the full decision, **including `approval_token`**, into the `gate` channel. LangGraph keeps every checkpoint, so the bearer token sits in plaintext in saver history. It is scrubbed only in the later commit checkpoint, which contradicts the "only the digest is stored" guarantee. | Pass only the `token_id` and digest through graph state and keep the bearer token in a request-scoped variable, or strip it in `_human_gate` and hand it to the commit node via `RunnableConfig`. Purge old checkpoints for the thread after commit. |
| AG2-08 | MEDIUM | Architecture (fidelity) | `src/agent/nodes.py:409-472`; `src/agent/c2_stages.py:383-412` | `workflow_steps` and `agent_runs` hard-code `status: "completed"` and set `started_at` to the time the worksheet was drafted. "Verification (Deterministic)" shows completed even when verification failed, and specialist runs show completed despite tool errors. | Derive step and agent status from real node outcomes: `tool_errors`, `verification_status`, and per-specialist start/end timestamps captured in `_wrap`. |
| AG2-09 | MEDIUM | Architecture | `src/agent/graph.py:469`; `src/agent/c2_stages.py:300-379` | C2 `flow_replan` routes straight back to `hypothesis_evaluation`. Accounts discovered by the widened graph never get KYC, registry or regulatory checks, so the benign hypothesis is judged on stale evidence. | After `flow_replan`, route through a scoped `parallel_specialists` re-run limited to new accounts, within a reserved budget, or record the gap explicitly as degraded evidence. |
| AG2-10 | MEDIUM | Budgets | `src/agent/loop.py:430,448`; `src/agent/c2_loop.py:93,161,211,317`; `src/llm/cost.py:63-67` | The LLM loops call `check_llm_allowed()` with a zero estimate, so a call is allowed whenever spend is below $0.15 and can overshoot by one call, or by two with the parallel C2 specialists. `estimate_prompt_ceiling_usd` exists but is never called. | Pass `estimate_prompt_ceiling_usd(model, trimmed_messages, max_tokens)` into `check_llm_allowed` before every `llm_client.chat`, and reserve the cost atomically for parallel branches. |
| AG2-11 | MEDIUM | Config | `src/llm/cost.py:18-45` vs `config/models.yaml:57-60`, `src/core/policy.py:337-343` | There are two price sources. `LLMClient` (the C1/C2 loops) uses a hard-coded slug table, while `chat_json` and the narrative use `policy.pricing`, which only has `default` at 0.40/1.60. The same `gpt-5-mini` call costs 0.25/2.00 on one path and 0.40/1.60 on the other. | Move the table into `config/models.yaml` under `pricing` and delete the code copy. Make `compute_call_cost_usd` delegate to `PolicyConfig.estimate_cost_usd`. |
| AG2-12 | MEDIUM | Architecture | `src/agent/c2_loop.py:117-127`; `src/agent/c2_routing.py:85-140` | If the supervisor's JSON fails to parse or validate, it silently falls back to static routing. No degraded note is added and `reasoning_mode` stays `llm_tool_loop`. | Append a degraded-evidence or `routing_plan.source="fallback"` marker with the validation error, and surface it in the worksheet and SSE. |
| AG2-13 | MEDIUM | Grounding | `src/core/verifier.py:162-189,325` | Prose amounts and percentages pass if they match **any** number in the registry or `calc_log` (including sums), regardless of which path or account they are attributed to. Citation relevance defaults to `True` when no category is known. | Bind each prose amount to the evidence ID cited in the same sentence and compare only against that record. Fail closed (`citations_relevant=False`) when the category is unknown. |
| AG2-14 | MEDIUM | Memory | `src/memory/store.py:91-105` | `trim_live_context` advances `cut` past `tool` messages. If the newest batch of parallel tool calls is larger than `keep`, the assistant tool-call message and all its replies are dropped. The pairs stay intact, but the model loses the evidence it just requested. | Move `cut` backwards to the owning `assistant` message, mirroring `trim_messages_with_summary` (`store.py:63-65`), or always keep the last complete tool batch. |
| AG2-15 | MEDIUM | Privacy / Concurrency | `src/api/services/erasure.py:187-203`; `src/agent/graph.py:225-245` | Erasure neither cancels nor locks threads still `running`. After the redaction commits, `_persist` / `save_checkpoint` and the saver rewrite full PII state for those threads. | Refuse erasure (409) or cancel and lock matching threads (`_lock_for_thread`) before purging, then re-check after the purge. |
| AG2-16 | MEDIUM | Typing (Decimal) | `src/agent/nodes.py:395,406`; `src/agent/c0_fixed.py:206-251`; `src/agent/tool_schemas.py:375-377`; `src/agent/drafting.py:54,102,215`; `src/agent/llm_client.py:306,351`; `src/agent/gathering.py:48,55` | Confidence values travel as `float` through drafting and the narrative before being re-quantised. Routing compares `float(retention_pct)`. This violates the Decimal rule for confidences and ratios, even though 4-dp values survive the round trip today. | Type these as `Decimal` (`Confidence`) end to end, compare `Decimal` against `Decimal` in `gathering.py`, and format only at the JSON boundary. |
| AG2-17 | MEDIUM | Concurrency | `src/agent/graph.py:427` (called from async `run_graph`, `graph.py:527`); `src/agent/llm_client.py:150-160`; `src/db/database.py:173` | `is_live_llm_active()` does synchronous SQLite I/O under the process-wide `_DB_LOCK` RLock, on the event-loop thread, while worker threads hold that lock for checkpoint writes. `verify_worksheet` also runs inline in async `approve` (`approval.py:251`). | Resolve the LLM flag via `asyncio.to_thread` before `select_graph`, and run the verifier with `to_thread`. |
| AG2-18 | MEDIUM | Logging | No stdlib `logging.Filter` in `src/`; e.g. `src/llm/client.py:257-259`, `src/mcp_servers/client.py:184-190` | Redaction is applied only on the Loki path (`loki_shipper.py:91-92`). Stdlib logs, which hold exception text and provider error bodies, reach stdout and container logs unredacted. | Install a root `logging.Filter` that applies `redact_text` to `record.msg` and `args` at startup (`main.py:_startup_sync`, `cli.py`). |
| AG2-19 | MEDIUM | DB / workflow | `src/db/database.py:80`; `src/db/case_repo.py:350-351`; `src/api/routes/investigations.py:46-52` | `cases.alert_id UNIQUE` allows only one case per alert, ever. A second investigation of an already committed alert, or of one closed as `request_info`, uses its full budget and reviewer time, then fails at commit with `ALREADY_COMMITTED`. | Either key uniqueness on `(alert_id, worksheet_id)` with a "superseded" link, or reject the investigation at intake (409) when a case exists. |
| AG2-20 | LOW | Graph | `src/agent/graph.py:147-149`; `src/core/policy.py:64` | `recursion_limit = 4(R+1)+8`, but a deterministic C2 pass takes 5 supersteps, so `max_replans ≥ 6` raises `GraphRecursionError`. `max_replans` has no upper bound. | Compute the limit per graph (`5R+12` for C2) or add `le=` bounds in `Budgets`. |
| AG2-21 | LOW | Config | `src/agent/c2_loop.py:62-67`; `src/agent/hypothesis_eval.py:396`; `src/llm/client.py:189`; `src/agent/graph.py:422-426` | Magic defaults: `SupervisorReplanCheck` 18 days / 4 hops / 0.15; `max_replans=3`; `LLMClient` timeout 60 s, never passed from `policy.timeouts.llm_call_seconds`. | Source these from `PolicyConfig` (graph bound defaults, `budgets`, `timeouts`). |
| AG2-22 | LOW | Security | `src/agent/llm_client.py:367-372`; `src/agent/prompts.py:88-103`; `src/agent/c2_loop.py:97-100` | The narrative-LLM evidence JSON and the alert `rule_name` / network accounts go into prompts without `<untrusted_data>`. The content is structured and already screened, so risk is low, but it is inconsistent with deny-by-default wrapping. | Wrap with `wrap_untrusted_data(..., "investigation_evidence")`, as `reasoning._wrap` does (`reasoning.py:144-145`). |
| AG2-23 | LOW | Dead code | `src/agent/graph.py:66-67,513-518,547-548` | The test-only crash hook (`stop_after_node`, `SimulatedCrashInterrupt`) lives in the production entry point. `estimate_prompt_ceiling_usd` is unused (see AG2-10). | Inject the crash hook via a test-only callback, or move it behind a fixture. |
| AG2-24 | LOW | Security | `src/db/case_repo.py:266-301` | `_validate_commit_token` never compares `tok["thread_id"]` with the `thread_id` argument, which is written into the audit row. | Check `tok["thread_id"] == thread_id` and raise `TOKEN_THREAD_MISMATCH`. |
| AG2-25 | LOW | Reducer | `src/agent/graph.py:110-122` | `_append_unique` dedupes `calc_log` / `tool_execution_log` by canonical JSON, so two legitimately identical calls (same tool and params) collapse into one entry. | Give each entry a monotonic `seq` or call ID before merging. |
| AG2-26 | LOW | Concurrency | `src/agent/graph.py:57,70-79` | `_THREAD_LOCKS` eviction checks `.locked()`, which can be `False` between release and the next waiter acquiring. Locks are also process-local only (single-worker assumption, `runner.py:256-260`). | Use a `WeakValueDictionary` of locks, or a DB advisory lock (PG `pg_advisory_xact_lock`) for multi-worker deployments. |
| AG2-27 | LOW | AuthZ | `src/api/routes/investigations.py:169-205` | Any analyst can reject or close any thread, including their own, and read any thread's state, stream or export. There is no ownership scoping. | Require `senior_reviewer` for reject, or exclude the requester, and scope reads by team or ownership if required. |
| AG2-28 | LOW | Privacy | `src/api/services/runner.py:336-358` | Every terminal event stores a full `state_dump` (transactions, KYC, messages) in `investigation_events` and streams it to every analyst. | Emit a minimal payload and let clients fetch state through `/state`, which is role-checked. |
| AG2-29 | LOW | Exceptions | `src/core/policy.py:326-329`; `src/mcp_servers/client.py:187-191` | Broad `except Exception` (documented with `noqa`). The MCP boundary turns client-side programming errors into `MCP_UNAVAILABLE`. | Narrow to `(InvalidOperation, ValueError, TypeError)`; at the MCP boundary catch `(McpError, httpx.HTTPError, OSError)` and let others raise. |
| AG2-30 | LOW | Lifecycle | `src/api/services/runner.py:23,383-386`; `src/api/main.py:60-69` | Background investigation tasks are neither cancelled nor awaited at shutdown, so they can outlive the MCP pool and HTTP client that lifespan closes. | Cancel and await `_TASKS` in the lifespan `finally` before closing pools. |
| AG2-31 | LOW | Architecture | `src/agent/c2_stages.py:102-104,136-137` | Specialist "supporting" and "contradicting" evidence is assigned by ID prefix, not by reasoning. | Take supporting and contradicting IDs from the specialist's structured output and validate them against the registry. |

31 findings in total: 1 CRITICAL, 3 HIGH, 15 MEDIUM, 12 LOW.

### Clean areas, verified by trace

- **Architecture:** `src/core/` is pure, with no FastAPI, LLM, MCP, DB or HTTP imports. FastAPI routes contain no SQL or prompts.
- **Typing and hygiene:** no mutable default arguments; no naive datetimes (`utc_now` / `utc_now_iso` everywhere, DTZ clean); no `print()` in `src/` (T20 clean).
- **Errors:** masked `500` responses carry a correlation id (`main.py:135-145`).
- **Configuration:** fail-fast `PolicyConfig` with `extra="forbid"` and range validators (`policy.py:35-393`); `validate_startup` refuses weak secrets outside dev (`config.py:139-162`).
- **Bank-records server:** parameterised SQL with `LIMIT ≤ 200`, `mode=ro`, `query_only` and a progress-handler deadline (`database.py:265-284`).
- **Case-actions server:** a SQLite authorizer restricts writes to four tables (`database.py:295-331`).
- **Metrics:** Prometheus labels are bounded: mode, disposition, model, server, tool and error code.

---

## 5. Test Suite Honesty & Coverage Gap Audit

### Over-mocked or tautological tests

None of the core security tests mock the verifier, the HMAC, `commit_case` or the graph. Approval, replay, tamper and double-approval tests use the real repo and SQLite (`test_approval_invalidation.py`, `test_adversarial_step6.py:145`, `test_security_step3.py:43`). Patches are confined to transport settings, `reasoning.chat_json` / `propose_plan` fakes (`test_intelligence_*`) and failure injection (`runner.execute_mode`, `tooling.call_mcp_tool`). That is acceptable.

Two weaker spots:

- **The Postgres backend is never exercised against a real server.** `test_audit_wave2.py:594` patches `use_postgres_active` and `test_audit_wave2_closure.py:351` unit-tests `translate_sql`. As a result AG2-05 and AG2-06 cannot be caught.
- **`sleep`-based waits** (`test_mcp_http_transport.py:43`, `test_audit_wave2_closure.py:101`, `test_adversarial_e2e_step6.py:361`) are polling loops with deadlines. They are acceptable, but could use readiness probes instead.

### Missing adversarial and edge-case tests

1. Guilt-claim negation and double-negative bypasses: the four probe strings in AG2-01, plus repeated-phrase cases where the first occurrence is negated and the second is not.
2. A concurrent approve-vs-reject race on one thread: the case table and worksheet status must agree (AG2-02).
3. An offline-labelled C1/C2 run with the LLM flag on and a key present must make zero HTTP calls (AG2-03).
4. A worksheet with no detected missing data must not claim out-of-network statements (AG2-04).
5. A live Postgres integration test (testcontainers or a CI service) for read-only enforcement, role reset on pool return and the write-scope guard (AG2-05, AG2-06).
6. Checkpoint history must never contain the `APPROVE:` bearer token (AG2-07).
7. A cost-cap test where one LLM call's cost would exceed the remaining budget, so the call must be refused beforehand (AG2-10).
8. A C2 replan that finds new accounts must trigger KYC for them or record a degraded note (AG2-09).
9. A prose amount attributed to the wrong path must fail grounding (AG2-13).
10. `trim_live_context` with a parallel tool batch larger than the window (AG2-14).
11. Erasure during a running thread (AG2-15).
12. `max_replans=6` through the deterministic C2 graph must not raise `GraphRecursionError` (AG2-20).

---

## 6. Prioritised, Dependency-Safe Remediation Plan

### Wave 1: critical security, state integrity and graph wiring

1. **AG2-01.** Harden `check_prohibited_claims` and the output guardrail together, then add the probe tests. Changing these checks may alter replayed worksheets, so run `make verify` and re-record the smoke cassette if hashes drift.
2. **AG2-02.** Add the status guard and `rowcount` check to `mark_rejected`, and run reject under the thread lock, plus a race test.
3. **AG2-03.** Tie `allow_llm` to the resolved LLM mode in `make_context`, and add the zero-HTTP test. This changes no existing replay results, because CI runs keyless.
4. **AG2-07.** Remove the bearer token from graph state and the checkpoint history, plus a test.
5. **AG2-04.** Replace the boilerplate with data-driven missing evidence and tighten `missing_evidence_stated`. This changes worksheet hashes, so regenerate `eval/replay_bundle` and the report via `python -m eval.report`.

### Wave 2: workflow resilience, budgets and architecture boundaries

6. AG2-10 and AG2-11: pre-call cost ceilings using a single, config-sourced price table.
7. AG2-05 and AG2-06: real Postgres read-only transactions and fail-closed roles, plus a live Postgres CI test.
8. AG2-09 and AG2-12: C2 scoped specialist re-run after replan, and labelled supervisor fallback.
9. AG2-15, AG2-19 and AG2-17: erasure locking, a one-case-per-alert intake check, and moving sync DB calls off the event loop.
10. AG2-08: derive telemetry from real outcomes (an SSE contract change; update `tests/test_frontend_integrity.py`).

### Wave 3: typing, complexity and adversarial hardening

11. AG2-16 (Decimal confidence end to end), AG2-13 (sentence-bound grounding), AG2-14 (trim fix).
12. AG2-20 to AG2-31: config-sourced defaults, recursion bound, test-hook removal, thread-id check, reducer sequence numbers, lock map, authorisation scope, minimal event payloads, narrowed exceptions, shutdown cancellation, structured specialist evidence.
13. Add the remaining missing tests from Section 5. Then run `make verify`, `python -m mypy src/ --strict` and the ruff gate after each wave.
