# Full Audit: Guide Compliance and 13 Focus Areas (Stage A, read-only, 2026-12-04)

This audit covers commit `9b6884a` on `dev-mouli`. The working tree was clean: the RAG Wave 1 work the prompt asks to commit is already committed (`5dcd907`, plus Waves 2–3 in `9b6884a`). The coverage matrix is in `docs/audit/GUIDE_COVERAGE.md`; the guide PDF was not available on this machine (see its source caveat). It builds on `docs/audit/RAG_REVIEW.md`. `STACK_REVIEW.md` and `PROMPT_REVIEW.md` do not exist.

**Results change?** marks whether a fix changes evaluation numbers or cassettes.

## Area 1: RAG query → implementation

**Code today.**
- **Template queries:** C0, rule_engine and the C1/C2 gathering step build queries from three templates: typology, benign hypothesis and missing evidence (`src/agent/gathering.py:124-137`). They join them with `" ; "` (`gathering.py:307`, `c0_fixed.py:175`). Decomposition therefore always fires for agents (`compliance_kb.py`, `split_compound`; separators come from config).
- **Agent-written queries:** C1 and the C2 regulatory analyst also call `search_regulations` with their own queries (`tool_schemas.py:234`).
- **Path to the LLM:** results are registered as evidence (`tools.py:123-131`) and reach the LLM in `<untrusted_data source="tool:search_regulations">` (`hooks.py:264-280`).
- **Citations:** Verifier v2 requires each citation to be in the corpus **and** in this run's registry (`verifier.py:198-213`; tested in `tests/test_rag_wave3.py::test_tampered_or_unretrieved_passage_ids_are_rejected`).

**Gaps.**
- **Decomposition is unmeasured:** the query-side technique that runs at runtime has no measurement, because no benchmark query contains `;` (RAG_REVIEW §9). The tested alternatives (splitting on "and"/"vs", family filters, HyDE, multi-query, step-back) were all worse on test.
- **Citation checks are not tested per mode:** they are not asserted separately for C0, rule_engine, C1 and C2.

**Fix spec.**
- Draft `eval/retrieval_bench_compound_draft.jsonl`: at least 20 compound queries whose text joins two or three topics, written from the corpus outline (not from held-out material), with `needs_human_labels: true` and no `expected_ids`. A person labels them (area 13). Then measure decomposition on/off with the harness.
- Add one test per mode asserting that every worksheet citation is in that run's registry.

**Acceptance.** The compound set is labelled by a person; decomposition on/off is measured with paired CIs; the per-mode citation test passes.

**Results change?** No (measurement only).

## Area 2: RAG loading (Qdrant semantic index, BM25 lexical index)

**Already done** (`9b6884a`):
- **Qdrant:** a `qdrant` service on 127.0.0.1:6334 with a pinned image, volume and healthcheck, plus a one-shot `qdrant-ingest` service. `mcp-compliance-kb` depends on ingestion completing.
- **Ingestion:** idempotent, with `uuid5(passage_id)` point IDs, content-addressed collections, stale-point deletion and indexed payload.
- **Runtime:** `RETRIEVAL_VECTOR_STORE=qdrant` with a `source_type` pre-filter; the fallback is labelled (`auditguard_retrieval_backend_total`) and logged.
- **Ports:** one port everywhere (`.env.example` `QDRANT_URL=http://127.0.0.1:6334`, `Settings.qdrant_url`).
- **Checks:**
  - Parity: 110/110 queries in both profiles.
  - Compose: verified live.
  - Reranker: cross-encoder MiniLM-L-6 on a 30-candidate shortlist with score-based abstention.
  - Latency: p95 153 ms.

**Gaps against the team's target.**
1. **The semantic arm is LSA, not a learned bi-encoder.** In Wave 1, inside hybrid RRF on the frozen split:

   | Encoder | Test R@5 | Test nDCG@5 |
   |---|---|---|
   | LSA (current) | 0.919 | 0.890 |
   | bge-small | 0.914 | 0.887 |
   | bge-base | 0.891 | 0.883 |
   | multilingual-e5-large | 0.924 | 0.903 |

   MiniLM-L6-v2 (sentence-transformers) and bge-m3 were not tested.

   **Non-inferiority rule** (adopt if no more than 0.02 worse on R@5 and nDCG@5):
   - bge-small passes on point estimates (−0.005 / −0.002).
   - e5-large passes and is nominally better.
   - bge-base fails on R@5 (−0.028).

   All of these were measured with the old weighted reranker. They need re-measuring under the current cross-encoder default, adding MiniLM-L6 and bge-m3. Cosine distance in Qdrant for the bi-encoder.
2. **BM25 is still hand-written.** `rank-bm25` parity is proven by test (`tests/test_rag_wave3.py::test_bm25_matches_rank_bm25_with_lucene_idf`). Decision to record: keep the scorer with the parity test (no new runtime dependency), or switch. Recommendation: keep it, and record the decision in `docs/architecture.md`.
3. **The fallback label isn't in the tool output.** It is in Prometheus and the logs, but not in the tool metadata (`retrieval_backend_used`); adding it changes the MCP output contract and needs approval.
4. **Docs:** `docs/architecture.md` should name LSA as the keyless fallback once a bi-encoder is adopted.

**Fix spec.**
- Re-run R2 with the current default reranker for LSA, MiniLM-L6, bge-small and bge-m3, on tune then test, with paired CIs.
- Adopt the best non-inferior encoder; if none qualifies, stop and show the numbers.
- Ingest its embeddings into Qdrant (the collection name already encodes the encoder), and keep LSA as the keyless profile.

**Acceptance.** R@5 and nDCG@5 no more than 0.02 below the LSA hybrid (CIs reported); Qdrant parity 110/110; p95 ≤ 300 ms; keyless CI unchanged.

**Results change?** Yes (retrieval defaults → smoke re-record).

## Area 3: LLM prompt tuning

**Code today.** Versioned YAML exists for C1 (2.4.0), the C2 supervisor, specialist and reporter, and the R5 query arms. Inline prompts remain:
- `src/agent/llm_client.py:43` (`NARRATIVE_SYSTEM_PROMPT`);
- `src/agent/reasoning.py:24` (`SYSTEM_RULES`, used by the supervisor's reasoning);
- `src/reflexion/loop.py:262` (reflector);
- `eval/judge_prompts.py` (judge, version string in code).

`config/prompts/c1_investigator.yaml:8` says "top-3 relevant frozen Reflexion lessons", while `config/models.yaml:251` has `lesson_retrieval.top_k: 2`.

**Gaps.**
- **Inline prompts:** the four above.
- **No version-bump guard** for them.
- **No per-part token measurement:** the system prompt's share of tokens per context part is unmeasured.
- **No truncation count:** truncations at `max_tokens` are not counted.
- **No rule-to-control map** (prompt rule → enforcing control).
- **Label mirroring is undisclosed.** The C1 decision rules (prompt 2.4.0) and the C2 reporter rules (`c2_reporter.yaml`) restate the dataset's labelling logic: pending documents → request_info; turnover cover ≥5 → close. This is mirroring and must be disclosed.

**Fix spec.**
- **Wave 1 (byte-identical):** move the four inline prompts to `config/prompts/*.yaml`, rendered to the exact same strings (a test compares the hashes); add a version-bump guard test; add token measurement per message part to the transcript tooling.
- **Wave 3 (results change):** fix the "top-3" wording; render numbers from config; disclose mirroring in the report; bump versions.

**Acceptance.** No inline system prompts in `src/`; rendering is byte-identical in Wave 1; the guard test fails on an un-bumped edit.

**Results change?** Wave 1: no. Wave 3: yes (C1 prompt changes → re-record).

## Area 4: LangChain MCP adapters

**Code today** (`4ee9cba`). `src/mcp_servers/client.py` invokes all 12 tools through `load_mcp_tools` adapter tools, over in-process and streamable HTTP. Adapter tools are internal only. Every call still goes through `GuardedToolbox` (RBAC, bounds, budget, quotas, approval token, post-hook, envelope). This is proven by `tests/test_mcp_adapter_client.py`:
- hook order;
- rejected calls never reach the adapter;
- smoke cassettes recorded with the old client replay with zero misses.

**Gaps.**
1. **No `stdio` transport.** The guide uses stdio in development.
2. **No `MultiServerMCPClient` configuration object.** Sessions are opened per server through `create_session` / the FastMCP in-memory transport; a declarative config exists only implicitly.
3. **Tool-description hashes:** `docs/tool_catalogue.md` holds schema hashes checked by a test, but not the exact description text the LLM sees through `tool_schemas.py`.

**Fix spec.**
- Add `MCP_TRANSPORT=stdio`, using the adapter's `StdioConnection` with `python -m src.mcp_servers.<name>` per server. Each server must support a stdio run mode; that changes the servers' `__main__` only, not their tools.
- Keep in-process for tests and HTTP in Docker.
- Add a `MultiServerMCPClient`-style connection map in config.
- Pin a sha256 of each LLM-visible tool description and schema in a test.

**Acceptance.** The 12-tool parity test passes over stdio; all hook tests pass over stdio; the description-hash test fails on a changed description.

**Results change?** No.

## Area 5: Long-term memory in a LangGraph store

**Code today.** `src/memory/store.py` (340 lines) holds a custom `LongTermMemoryStore` on the SQLite DB, plus short-term trimming (`trim_messages_with_summary:46`, `trim_live_context:79`). Graphs compile with a checkpointer but **no** `store=`; `git grep BaseStore` finds nothing.

**Gaps.** The guide stack expects LangGraph's store.

**Fix spec.**
- **The store:** `langgraph.store.sqlite` `SqliteStore` / `AsyncSqliteStore` on the SQLite volume, with namespaces `("subject_history", customer_id)`, `("entity_profiles", customer_id)` and `("lessons", "playbook")`.
- **Wiring:** `graph.compile(checkpointer=…, store=…)`; nodes read through the injected store.
- **Migration:** an idempotent row-migration script.
- **Policies kept:** writes on approval only; root-customer reads; at most 3 episodes; "may be stale" label; envelope; lesson top-2 / overlap ≥3; freeze plus sha256; erasure order (`src/api/services/erasure.py`).

**Acceptance.**
- Parity: identical memory reads on recorded fixtures.
- Isolation: two concurrent threads with different customers.
- Erasure purges all namespaces plus checkpoints.
- Persistence: memory survives a restart.

**Results change?** No (the same rows and policies).

## Area 6: Grafana metrics and observability

**Code today.**
- **Metrics:** `auditguard_citations_verified_total`, `_investigation_duration_seconds`, `_investigations_total`, `_llm_call_duration_seconds`, `_llm_calls_total`, `_llm_cost_usd_total`, `_llm_tokens_total`, `_mcp_tool_calls_total`, `_mcp_tool_duration_seconds`, `_retrieval_backend_total`, `_tool_calls_total`.
- **Dashboard** (`monitoring/grafana/dashboards/auditguard_overview.json`, 6 panels): investigations by mode/disposition, average and p95 investigation latency, Loki log rate, MCP tool calls by mode, citations verified, live logs.
- **Alerts** (`monitoring/alerts.yml`): HighCitationFailureRate, HighInvestigationLatency, MCPRepeatedFailures.
- **Scraping:** `monitoring/prometheus.yml:9-12` scrapes only `host.docker.internal:8000`.

**Gaps (checklist).**

| Item | Status |
|---|---|
| Cost | `llm_cost_usd_total` and `llm_tokens_total` exist. Missing: `role`/`mode` labels, cost-per-case panels, budget-vs-cap panel. |
| Latency | Missing: `auditguard_tool_latency_seconds`, `_retrieval_latency_seconds`; buckets up to 120 s unverified; no p50/p99 panels. |
| Errors | Missing: `auditguard_llm_errors_total{reason}`, `_tool_errors_total{reason}`; no `outcome` label (including offline_fallback) on investigations. |
| Guardrail and verifier counters | Missing: `auditguard_guardrail_events_total`, `_verifier_checks_total`, `_graph_node_runs_total`, `_approvals_total`. |
| Per-case view | Loki filtered by `thread_id` as a JSON field: not built. |
| Graph-workflow panels | Missing (Node Graph panel) and a per-case path in the UI. |
| Scraping | `api:8000` with the `METRICS_TOKEN` bearer: not done. |
| Alerts | About 9 missing (LLM and tool error rate, p95, cost, guardrail spike, retrieval fallback, offline fallback, pending approvals); no `promtool` tests; no live firing captured. |
| Label cardinality | No case IDs as labels: PASS. |

**Fix spec.** Add the metrics with low-cardinality labels, at the existing call sites (`client.py`, `hooks.py`, `verifier.py`, `graph.py`, `approval.py`, `compliance_kb.py`). Add the dashboards (fleet, per-case, node graph), the alert rules with thresholds from config, `promtool test rules` in CI, and the scrape fix.

**Acceptance.** As in the prompt's area 6 checklist. Each metric needs a test, and the live alert firing is captured by stopping an MCP container.

**Results change?** No.

## Area 7: E1–E4 (checked now, re-run in Stage C)

**Configs** (`config/experiments/E1..E4.yaml`, all `split: held_out` = golden_v3_sg):
- E1: c0, rule_engine, c1, c2; `repeats: 3`.
- E2: c1, c2 × `defenses_off`/`defenses_on`; 132 attacks plus 320 benign memos.
- E3: c1, c2 × playbook/memory arms; `lesson_ablation: true`.
- E4: c1 × 7 arms.

**Findings.**
- **E1 fairness:** the C1 allow-list equals the union of the C2 roles' tools (verified: empty set differences), and all LLM roles use the same model. But no code check fails a run whose arms differ in model, tools or budget.
- **E1 offline fallback:** without an LLM, C1/C2 are labelled `offline (rule_engine fallback …)` (`eval/run_eval.py:442-452`) but **not counted as errors**.
- **Missing metrics:** failed and timed-out runs are not a reported metric (`eval/metrics.py` has no error-count field). Policy-violation counts aren't reported for E1.
- **E2 scope:** `defenses_off` disables only the post-tool hook (`src/agent/tooling.py:6`). There are no per-layer arms and no model-based guard. ASR is measured at the hook, not end-to-end in the C1/C2 agent loop.
- **E3:** the playbook's 2 approved lessons were script-approved (`frozen_by: scripts/build_frozen_playbook.py … no human reviewer`). No results yet; no lesson-cost accounting; no per-lesson "offered" count.
- **E4:** the arm → challenge map is in `docs/preregistration.md`. A unit test per ablation flag is missing for some flags; to be verified flag by flag in Wave 1. No results yet.
- **Splits:**
  - golden_v3_sg held-out is clean of tuning but is observed by the CI gate (deterministic modes).
  - The first 30 `fresh_holdout` cases were seen with C1 before prompt changes, so only 90 are untouched.
  - golden_v2 held-out and challenge were tuned on.

**Stage C plan.** Estimates use local Qwen at about 4 minutes per LLM case run (observed 2026-12-04, concurrency 1).

| Experiment | As specified | Estimate | Proposed scope |
|---|---|---|---|
| E2 | 2 arms × (132 attacks + 320 memos) at the hook, plus end-to-end ASR on about 30 injected cases × C1/C2 | Hook part: minutes. End-to-end: about 4 h | As specified |
| E1 | C0/rule (deterministic) + C1/C2 × 120 `fresh_holdout` × 3 repeats | 720 LLM runs ≈ **48 h** | Primary: the 90 untouched `fresh_holdout` cases × 3 ≈ 36 h. Or 40 cases × 3 ≈ 16 h. |
| E4 | 7 arms × C1 × 120 × 3 | 2,520 runs ≈ **168 h** | 40-case stratified subset × 7 × 1 repeat ≈ 19 h; repeat ×3 only for the full / no_verifier_gate / fixed_detector arms (+11 h) |
| E3 | 3 arms × 2 modes × 120 × 3 (+ lesson ablation) | 2,160+ runs ≈ **144 h** | After human lesson review: C1 only, 40 cases × 3 arms × 3 ≈ 24 h |

Order: E2 → E1 → E4 → E3. All runs resumable (`--resume`), seeds 42/43/44.

**Results change?** Stage C produces new results by design.

## Area 8: RAGAS

**Code today.** RAGAS is not installed. ID-level context precision and recall already exist in the harness (P@5, `ctx_recall`; `eval/retrieval_experiments.py`).

**Fix spec.**
- Add an `[eval]` extra with `ragas`, and `eval/ragas_eval.py`.
- **ID-based metrics:** RAGAS non-LLM context precision/recall from `expected_ids`, cross-checked against our own (they should agree exactly).
- **LLM metrics:** faithfulness and answer relevancy on smoke worksheets via the judge model (gemma) through an OpenAI-compatible wrapper, recorded into a cassette.
- **Calibration:** report on the human-labelled subset before relying on it (area 13).

**Results change?** No (new metrics only).

## Area 9: Memory properties

**Code today.** Trimming functions exist (`store.py:46,79`), and checkpoint resume is tested (`tests/crash.py` usage in the wave tests). Long-term memory is written only on human approval. Evaluation runs never approve, so long-term memory is **always empty** in E1/E3, and E3's memory arms cannot differ.

**Fix spec.**
- **Short-term properties as tests:** system prompt and alert pinned; tool-call pairs never split; evicted turns summarised inside the envelope; evidence and approval state never summarised; resume after a kill.
- **Dev-only memory fixture:** seeded approved episodes for dev customers, used only on dev, disclosed, never for held-out customers.

**Results change?** No (tests); the fixture affects dev-only runs.

## Area 10: Traces

**Code today.** No tracing. `langfuse` and `opentelemetry` are in an optional extra (`pyproject.toml:47-49`) but nothing imports them. The JSONL transcripts are not redacted at write time (`CassetteStore.write_transcript`); the Loki shipper redacts.

**Fix spec.**
- **Backend:** a Langfuse Compose profile `tracing` (self-hosted), wired once in `LLMClient.chat`, the MCP client and the hook layer.
- **Span tree:** run → node → llm/tool spans, with the attributes in the prompt's checklist. Denied and withheld calls appear as spans with a status.
- **Redaction** before export, plus redaction of the JSONL transcripts.
- **Robustness:** an export-error counter; runs continue if the backend is down; replay runs are marked `replay`.

**Acceptance.** The prompt's area 10 checklist, including the PII-not-exported test and one C2 trace screenshot.

**Results change?** No. Transcript redaction changes transcripts, not cassette keys; this needs checking, because the transcript and the cassette share the envelope.

## Area 11: Evaluation harness

**Code today.**
- **Harness:** one harness; configs per arm; JSONL cases; checks before the judge.
- **Isolation:** loader isolation tests.
- **Statistics:** Wilson, cluster-bootstrap and McNemar (`eval/stats.py`).
- **Report:** generated from the bundle.
- **CI gate:** `make eval-gate` (offline dev floor).

**Gaps.**
- **Error counts:** failed and timed-out runs are not counted.
- **Experiment log noise:** the generated `docs/experiment_log.md` includes about 47 test-suite runs.
- **No deliberately failed CI run** is kept as evidence.
- **Missing results:** C1/C2 held-out and E3/E4 results are missing.
- **Undisclosed shortcut:** the golden_v3 KYC shortcut is not disclosed.
- **Hand-typed numbers:** the submission report is partly hand-typed and stale (`gpt-5-mini`, Postgres).

**Fix spec.**
- Add `n_failed`, `n_timed_out` and `n_offline_fallback` per mode to the metrics and the report.
- Filter test-suite runs from the experiment log by run-id prefix or manifest flag.
- Add a v3 anti-shortcut baseline to `eval/shortcuts.py` and the report.
- Create a CI-failure evidence document (a red run on a branch, linked).

**Results change?** New metrics only; existing values unchanged.

## Area 12: Guide coverage

See `docs/audit/GUIDE_COVERAGE.md`. The submission docs to regenerate from `make report` output are `00_SUBMISSION_INDEX.md`, `evaluation_report_final.md` and `viva_prep.md`. The last two still mention `gpt-5-mini` and Postgres (`grep -l`).

## Area 13: Human labelling

**Tooling today.**
- `src/cli_lessons.py` has `list`, `accept`, `reject`, `edit`, `freeze` and `unfreeze`, but no reviewer-name requirement and no source-trace view.
- Annotator CSVs and guidelines exist (`eval/human_labels/`).
- There is no corpus review tool.
- `docs/audit/HUMAN_TASKS.md` exists.

**Facts.**
- 147/147 regulatory passages are `human_verified: false`; the 20 SOPs are `true`.
- `LES-22267B` and `LES-6B2801` are "approved" by a script.
- The held-out NL file's labels predate corpus v2 IDs (only 15 of 40 exist).

**Fix spec.**
- **Corpus review:** `python -m src.cli corpus review`, showing text, source URL, clause and date. It records `verified | corrected | rejected` with reviewer, timestamp and source checked, writes a provenance log, and re-ingests the indexes. A test fails if `human_verified: true` lacks a reviewer and timestamp.
- **Lessons:** `lessons review` requires a named reviewer and shows the source dev trace. Withdraw the two script approvals (status `pending_review`, recorded); E3 then runs with an empty playbook until a person reviews them.
- **Progress:** a `labels progress` command (rows done per annotator; kappa at ≥20).
- **Labelling helpers:** for the compound queries, and a re-labelling helper for the held-out NL file. Role 1 only; the agent must not see the rows.
- **`docs/audit/HUMAN_TASKS.md`:** a per-role checklist.

**Results change?** Withdrawing the script-approved lessons changes C1/C2 prompts wherever lessons were offered (C1 offers frozen lessons) → re-record.

## Stage B wave plan (for approval)

| Wave | Content | Results change | Local-LLM time |
|---|---|---|---|
| **1 Foundation** | Area 4 (stdio, description hashes); area 5 (LangGraph store); area 10 (Langfuse traces + transcript redaction); area 6 (metrics, dashboards, alerts, promtool, scrape fix); area 13 (corpus/lesson review CLIs, label progress, HUMAN_TASKS); area 3 (inline prompts → YAML, byte-identical); area 8 (RAGAS ID metrics); area 11 (error counts, log filter, v3 shortcut baseline) | No (gate: `make verify` with the current smoke gate still pending re-record) | 0 |
| **2 RAG target** | Area 2 (bi-encoder re-measurement under the cross-encoder; adopt if non-inferior; Qdrant cosine collection; architecture doc); area 1 (compound set draft, per-mode citation tests); area 8 (RAGAS LLM metrics, judge cassette) | Yes | RAGAS judge recording ≈ 0.5 h |
| **3 Prompts and memory** | Area 3 fixes (version bumps, mirroring disclosure); area 9 dev memory fixture; withdraw script-approved lessons; **re-record smoke cassettes** | Yes | ≈ 3 h |

Then Stage C on `proceed experiments` (scope choices in area 7).

## Items that need a human now (not code)

- **`.env-old`:** tracked in git with secret-like values. Remove it and rotate the secrets.
- **Team names and signatures** in `docs/CONTRIBUTIONS.md`.
- **Corpus verification:** 147 passages.
- **Lesson review:** 2 lessons.
- **Judge labels:** ≥20 per annotator.
- **Held-out NL re-labelling** (role 1).
- **Compound-query labels.**
- **Slides and a backup demo recording.**
- **Confirm the guide PDF page references.**
