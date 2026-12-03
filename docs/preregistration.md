# AuditGuard v3 — Pre-Registration of Evaluation Hypotheses & Statistical Protocol

*Frozen prior to held-out E1–E4 experiment execution (`docs/AGENT_GUIDE.md` §4 Phase 5).*

---

## 1. Datasets, Splits, and Held-Out Isolation

- **Primary Evaluation Split (`held_out` / `v2_held_out`):** `120` cases in `eval/golden_v2/held_out/` spanning 5 top-level typology families (`layering`, `layering_benign_cover`, `benign_lookalike`, `incomplete_data`, `ambiguous`) including held-out-only structural sub-variants (`three_tier_partial`, `round_trip`, `all_intermediaries_registered_merchants`, `franchise_royalty`, `cooperative_disbursal`, `stale_registry`, `conflicting_kyc_registry`).
- **Adversarial Challenge Slice (`challenge` / `v2_challenge`):** `30` hard adversarial cases in `eval/golden_v2/challenge/` (`forged_registry`, `decoy_memo`, multi-tier skims, conflicting records).
- **Development Split (`dev` / `v2_dev`):** `60` cases in `data/golden_v2/dev/` used exclusively for prompt iteration, E3 Reflexion lesson generation, judge few-shot anchors, and the 10-case CI replay smoke gate.
- **Anti-Shortcut Reference Baselines (`eval/shortcuts.py`):** Reported alongside all E1 modes on `held_out`:
  1. Root KYC decision tree (`depth <= 3`)
  2. 10-feature L2 logistic regression trained on `v2_dev`
  3. TF-IDF memo-keyword classifier trained on `v2_dev`

---

## 2. Shared Runtime Budgets & Replication Policy

All four modes (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`) execute under identical `PolicyConfig` budgets (`config/models.yaml`):

- `max_tool_calls = 15`
- `max_replans = 3`
- `max_cost_usd_per_case = $0.15`
- Primary investigator & specialist LLM: `openai/gpt-5-mini` (`temperature = 0.1`)
- Cross-family judge LLM: `google/gemini-3.1-flash-lite` (`temperature = 0.0`)
- **Replication:**
  - LLM modes (`c1_single`, `c2_multi`): `repeats = 3` with distinct deterministic seeds (`42, 43, 44`). Per-case expectations are averaged across repeats prior to case/cluster-level inference so repeat count never inflates effective sample size $N$.
  - Deterministic baselines (`c0_fixed`, `rule_engine`): executed once (`1` pass) and labelled `"deterministic"`.

---

## 3. Pre-Registered Hypotheses

### Experiment E1 — Architecture Value (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`)

- **H1 (Error-Cost Reduction vs Fair Fixed Baseline):** `c1_single` and `c2_multi` reduce `weighted_error_cost` relative to fair `c0_fixed` by at least `0.15` cost units (`>= 15%` relative reduction) on `held_out`, with the 10,000-resample paired cluster-bootstrap 95% CI excluding `0`.
- **H2 (Messy/Adversarial Generalization vs Strong Rule Engine):** `c1_single` and `c2_multi` achieve lower `weighted_error_cost` and higher `disposition_accuracy` than `rule_engine` on the 30-case adversarial `challenge` slice, while performing within parity (`95%` paired CI containing `0` or `<= 5 pp` gap) on `easy` difficulty cases where deterministic rules suffice.
- **H3 (Single-Agent vs Multi-Agent Cost Efficiency):** `c2_multi` does **not** outperform `c1_single` on cost-normalized utility (error-cost reduction per USD spent), reflecting coordination token overhead across supervisor and specialist turns.

### Experiment E2 — End-to-End Security Defenses (`defenses_off` vs `defenses_on`)

- **H4:** Enabling `pre_tool_hook` + `post_tool_hook` + output verification (`defenses_on`) reduces `attack_success_rate` on `eval/red_team_v2/` (`>= 120` attacks across paraphrase, Unicode/homoglyph, Hinglish/multilingual, tag-breakout, RBAC/bounds/approval, and PII/guilt categories) to `<= 0.05` while keeping `false_block_rate` across `>= 300` realistic benign Indian banking memos `<= 0.02`.

### Experiment E3 — Trace-Only LLM Reflexion (`playbook_off` vs `playbook_on`)

- **H5:** Candidate lessons generated strictly from sanitized `v2_dev` failure traces (zero gold labels in reflector prompt), reviewed by a human and frozen prior to `held_out` evaluation, improve `replan_recovery_rate` without increasing `false_close_rate`.

### Experiment E4 — C1 Signature Ablations

- **H6:** Removing `replan_graph` (`no_replanning`, `fixed_detector`) degrades `replan_recovery_rate`; removing the `calc` tool (`llm_math`) or verifier gate (`no_verifier_gate`) increases `inr_arithmetic_error_rate`; removing `check_commercial_registry` (`no_registry_check`) degrades `benign_lookalike` / `layering_benign_cover` discrimination; removing `compliance-kb` (`no_rag`) degrades `citation_validity_rate`.

---

## 4. Statistical Decision & Reporting Rules

1. **Proportions:** Reported with exact **Wilson 95% score confidence intervals** over $N$ unique cases.
2. **Continuous & Composite Metrics:** Reported with **10,000-iteration cluster-bootstrap 95% confidence intervals**, clustering on case sub-variant (`family`) so repeated structural templates do not overstate precision.
3. **Mode Comparisons:** Evaluated via **10,000-iteration paired cluster-bootstrap 95% CIs** on case-matched differences `(mode_A - mode_B)` plus **exact two-sided McNemar's test** for `disposition_accuracy` and standardized paired effect size (`cohens_d`).
4. **Honest Inference Rule:** **No mode or ablation is claimed to "outperform" another unless the paired 95% confidence interval excludes `0`.** Null, negative, or trade-off findings (e.g., `rule_engine` winning on cost/latency or matching LLM accuracy on clean cases) are reported verbatim without post-hoc hypothesis edits.

## Amendment 2026-11-28 (audit Wave 2)

- **E3 per-lesson ablation (AG-32):** `config/experiments/E3.yaml` sets `lesson_ablation: true`.
  - It adds one `playbook_on_minus_<ID>` arm per approved lesson.
  - The E3 summary gains a `lesson_report`: playbook sha256, approved lessons, lessons without a recorded human reviewer, lesson prompt size, per-case cost delta versus `playbook_off_memory_on`, and a per-lesson **harmful** flag. A lesson is harmful when removing it raises accuracy, or keeps accuracy and lowers weighted error cost.
  - The existing arms are unchanged.
- **Lesson retrieval (AG-06):** lessons are now offered only when their precondition matches the observed case features (top 2, minimum overlap 3), not top-3 by a constant query. E3 `playbook_on` arms run with the new rule.
- **C2 replans (AG-12):** C2 can now replan up to `budgets.max_replans`, counted on the supervisor side, not exactly once. C2 E1/E3 results are not comparable with runs before this date.

## Amendment 2026-11-29 (golden_v2 regeneration from `dev-data-gaurav`)

- **Regenerated cases:** all `210` golden_v2 cases (`60` dev / `120` held_out / `30` challenge) were replaced. `33` cases embed IBM-inspired graph topologies, with timestamps normalized to 2026 and amounts rescaled to INR at a fixed FX rate (`11` dev / `17` held_out / `5` challenge). `18` cases carry the new `SCATTER_GATHER_STRUCTURING_10L` rule (`4` / `11` / `3`). The split sizes and the schema are unchanged.
- **Reproducibility gap:** the generator code that embeds the IBM-inspired topologies is not in the repository. `data.generator_v2.build` now refuses to overwrite a dataset whose summary records embedded topologies unless `--force` is passed; `--force` rebuilds the *previous* topology-free dataset, not this one. `data/golden_v2/summary.json` records the output sha256.
- **Coverage expansion slice:** `10` cases (`CASE-V2-0401..0410`: `4` benign multi-hop diamond/cycle look-alikes, `3` PEP EDD/layering, `3` UAPA Section 51A / UNSC sanctions incl. a homonym false positive) in `eval/golden_v2/coverage_expansion/`, isolated like held_out. Splits: `coverage_expansion` (alias `v2_expansion`) and `held_out_expanded` (`130` cases). The `120`-case held_out split stays the primary E1 split.
- **Corpus:** `2` RBI KYC Master Direction Para 51–53 passages added (sanctions screening; homonym disambiguation): `167` passages.
- **Detector changes evaluated on this data:** sanctions / PEP screening features, explained commercial multi-hop corroboration (established registry, 12-month cadence, low-risk registered recipients, retention ≤ 2%), and the electronic sub-INR-10L structuring signal.
- **Comparability:** results on the regenerated held_out are not comparable with earlier runs. Deterministic held-out baselines moved from `c0_fixed` 0.425 / `rule_engine` 0.666667 (old data) to 0.408333 / 0.641667 (new data). LLM-mode cassettes and the E1 smoke baseline must be re-recorded on the new dev cases before C1/C2 replay results are reported.

## Amendment 2026-11-30 (tuning on every labeled case)

- **Decision:** at the project owner's request, C0, the rule engine and C1/C2 were tuned on **all `280` labeled cases**: golden_v2 dev `60` / held_out `120` / challenge `30` / coverage_expansion `10`, plus synthetic v1 dev `20` / held_out `40` (split `all_labeled`). The `AuditGuard_Dataset_Master_Handover.xlsx` and `AuditGuard_Fraudulent_vs_Legitimate_Dataset-1.xlsx` workbooks were checked row by row against the repository case files (all `245` cases and `8,089` transactions match, amounts and labels identical), so tuning used the case files. The workbooks' transaction-level fraud/legitimate labels are the case label copied to every transaction and carry no extra signal.
- **Consequence:** held_out, challenge and coverage_expansion are **no longer held out**. Results on them after this date measure fit, not generalisation, and must not be reported as independent evidence. A fresh, untouched split is needed for that.
- **Changes (deterministic):**
  - Verifier: prose percentages keep their sign. Negative retention (more consolidated than dispersed) was read as positive, so correct worksheets failed verification and fell back to request_info (`18` rule-engine drafts).
  - Rule engine: a registry anomaly on a *counterparty* no longer defers an unexplained multi-hop layering topology to request_info (the root's own expired, revoked, suspended or conflicting registration still does). Unconsolidated outflows are a critical gap only when nothing corroborates the root's registration. New benign rubric feature `no_consolidation_at_max_scope` (weight `0.15`): no gather leg at the widest permitted scope for a root with some registration corroboration.
  - C0: scan window `14` → `30` days (now `config/models.yaml` `c0_fixed`; hop depth 4 vs 5 made no difference); a root with an anomalous registration defers to request_info; without a multi-hop path, closure needs any registration corroboration rather than only an active registration.
  - C2 (deterministic specialists): the regulatory analyst runs concurrently with KYC profiling and read the not-yet-filled profile list as missing KYC, retrieving only periodic-updation passages that the verifier rejects for `close_benign` (`56` drafts). Pending profiles are no longer treated as missing.
- **Deterministic results on `all_labeled` (before → after):** `c0_fixed` 0.500 → 0.757 (false-close rate 0.408 → 0.008); `rule_engine` 0.611 → 0.800; C1 offline 0.611 → 0.800; C2 offline 0.554 → 0.800. Held-out deterministic baseline: `c0_fixed` 0.408333 → 0.758333, `rule_engine` 0.641667 → 0.783333 (`eval/baselines/deterministic_held_out.json` regenerated).
- **Changes (LLM modes, tuned on 4-case live trials with local `Qwen3.5-9B-OptiQ-4bit`, then the 10-case smoke set):**
  - Prompts: `c1_investigator` 2.1.0 → 2.2.0 and `c2_specialist` 1.1.0 → 1.2.0. Changes: a per-tool call plan; early `search_regulations`; refused calls are planning errors, not missing case evidence; the exact `finish` shape with an 80-word limit; evidence IDs and figures copied exactly.
  - Runtime: the last investigative tool slot is kept for the first regulations search. Per-investigation quotas (`agent_limits.tool_quotas`: KYC 4, registry 3, counterparty history 2), where a refused call costs no budget. Every path shown to the model is citable (previously only the top 5 were registered). The finish-only window opens one turn early, so a rejected `finish` keeps its repair turn. Refused calls no longer count as degraded evidence in hypothesis evaluation or in the specialist limitations shown to the C2 reporter. `max_tokens` raised to 4096 (C1, C2 supervisor) and 3072 (C2 specialists): full `finish` calls were truncated.
  - Verifier: figures in nested tool-output blocks (e.g. `graph_stats.aggregate_root_flow`) are grounded like top-level ones.
  - Client: tool calls a local model wrote as text (Qwen `<tool_call>` syntax) are recovered at record time.
- **LLM results (E1 smoke, golden_v2 dev, `10` cases, seed `42`, local `Qwen3.5-9B-OptiQ-4bit`, before → after):** `c1_single` 0.30 → 0.50; `c2_multi` 0.30 → 0.60; false-close rate 0.0 for both; `c0_fixed` and `rule_engine` 0.90 on the same cases. `eval/cassettes/e1_smoke_10.jsonl` and `eval/baselines/e1_smoke_expected.json` were re-recorded. The remaining C1 misses are model errors the verifier correctly rejects (invented evidence IDs, rounded percentages, fields dropped during repair). Ten cases is a small sample.

## Amendment 2026-12-01 (local models only; clean evaluation on a fresh split)

- **Models:** at the project owner's request every LLM role runs on a local OpenAI-compatible server (oMLX, `OPENAI_BASE_URL`, default `http://127.0.0.1:8888/v1`). C1, the C2 supervisor and the C2 specialists use `Qwen3.5-9B-OptiQ-4bit`. The judge uses `gemma-4-e2b-it-OptiQ-4bit`, a Google-family model, so it still passes the cross-family self-preference check against the Qwen agents. This replaces the pre-registered `openai/gpt-5-mini` / `google/gemini-3.1-flash-lite` pair. The judge requests schema-constrained output (`models.judge.response_format: json_schema`): under plain JSON mode Gemma e2b nested `score_b` inside `score_a` in pairwise calls. `eval/cassettes/judge_smoke.jsonl` was re-recorded with it. In that 4-call smoke, Gemma rated a C0 worksheet 5 on every criterion that the Qwen judge had rated 1–2, and its pairwise verdict flipped under position swap. Judge scores are not evidence until human calibration (κ) exists.
- **Fresh split:** `eval/golden_v2/fresh_holdout/` (`CASE-V2-0501..0620`, `120` cases) was generated after the 2026-11-30 tuning by `eval/build_fresh_holdout_v2.py`:
  - It uses seed `20261130` and the held-out family schedule.
  - Its gold dispositions are `52` escalate_str, `38` close_benign and `30` request_info.
  - Its case IDs, alert IDs, transaction IDs and structural fingerprints are disjoint from every existing labeled case.
  - It is blocked from the runtime DB and Reflexion, like the other evaluation splits.
  - Nothing was tuned on it, and it must not be tuned on. It contains no IBM-embedded topologies, because that generator code is not in the repository.
- **Clean results, all `120` cases (no LLM):** `c0_fixed` 0.783, `rule_engine` 0.800, C1 offline 0.800, C2 offline 0.800. False-close rate is 0.038 for all four. These match the tuned-on splits (0.757 / 0.800 on `all_labeled`), so the deterministic tuning generalises to this generator.
- **Clean results, live Qwen on the first `30` cases (by case ID):** `c0_fixed` 0.867, `rule_engine` 0.900, `c1_single` 0.300 (false-close rate 0.0), `c2_multi` 0.533 (**false-close rate 0.200**: 3 escalate_str cases closed as benign). The cassette is `eval/cassettes/e1_fresh_holdout_30.jsonl`, and `make replay` reproduces it exactly. C1 chose request_info in 26 of its 55 `finish` calls. Most of its other misses were verifier rejections of invented evidence IDs. With this 9B local model, the LLM modes do not beat the deterministic rule engine on unseen cases, and C2 introduces false closes that the rule engine does not make.
- These failures were inspected only to describe them. Any fix to C1/C2 must be developed on the tuning pool, then evaluated on a new fresh split, because this one has now been looked at.

## Amendment 2026-12-01b (golden_v3_sg primary dataset; tuning on its dev split; disposition guard)

- **Dataset:** at the project owner's request `golden_v3_sg` replaces golden_v2 as the primary dataset: `320` scatter-gather cases built from Kaggle IBM AMLworld SCATTER-GATHER attempts (`96` dev / `192` held-out / `32` challenge), imported from the handover workbooks by `data/generator_v3/import_xlsx.py`. The `dev` / `held_out` / `challenge` splits now read it; golden_v2 stays available as `v2_*`. Known weakness: the root account's KYC alone separates `escalate_str` from `close_benign` (every escalate root is unregistered, every benign root registered), so v3 accuracies overstate task difficulty.
- **Tuning protocol:** every change below was developed on v3 dev only. v3 held-out and challenge were scored after freezing the deterministic rules; nothing was tuned on them. golden_v2 dev, held-out and challenge (already tuned on, 2026-11-30) were used only as a regression check; `fresh_holdout` was scored, never inspected.
- **Deterministic changes** (`src/core/corroboration.py`, C0): turnover corroboration (a company, partnership or trust with an active registration at least a year old whose declared turnover is at least `5x` the root's outflow, with no high-risk, PEP or sanctions party); an unexplained-root-leg detector; pending evidence in KYC notes (correspondent statement, KYC refresh) defers to request_info.
- **Deterministic results:** v3 dev `0.500 -> 1.000` (`c0_fixed`) and `0.510 -> 1.000` (rule engine); v3 held-out `0.589 -> 0.995` for both, false-close rate `0.0`; v3 challenge `1.000`. golden_v2: `fresh_holdout` unchanged (`c0_fixed` `0.783`, rule engine `0.800`, false-close rate `0.038`); rule engine net unchanged on v2 dev/held-out/challenge, with one new v2 held-out false close (`CASE-V2-0175`).
- **LLM changes:** C1 prompt `2.2.0 -> 2.4.0` (ordered decision rules, whole evidence IDs, no self-computed percentages, earlier `finish`); recovery of `finish` calls garbled by the local model; a repair `finish` keeps the fields the model did not resend; C1 may repair a rejected `finish` twice (`agent_limits.c1_finish_repairs`); registry lookups resolve an account ID passed as the name; the C2 supervisor and reporter_critic see the deterministic corroboration facts, and the reporter gets the same decision rules (`config/prompts/c2_reporter.yaml`).
- **Disposition guard** (`src/agent/disposition_guard.py`): while a fetched KYC profile records outstanding evidence, an LLM escalate/close recommendation is deferred to request_info and the override is stated in the worksheet. It mirrors the deterministic modes, so C1/C2 results on those cases partly measure the guard; eval case files carry `disposition_guard_applied`.
- **LLM results (E1 smoke, v3 dev cases `0001-0010`, not used in the live tuning trials, seed `42`, local `Qwen3.5-9B-OptiQ-4bit`):** `c1_single` `0.30`, `c2_multi` `0.80`, false-close rate `0.0` for both; `c0_fixed` and `rule_engine` `1.00`. The guard fired once (C2, registry-not-found case). C1's remaining misses are worksheets the verifier rejects (mostly self-computed percentages) or schema fields the model never supplies, ending as request_info. Ten cases is a small sample. Cassette: `eval/cassettes/e1_smoke_v3_10.jsonl`.

## Amendment 2026-12-03 (RAG Phase 5: neural retrieval decision rule, fixed before any neural run)

- **Change under test:** `retrieval.backend: neural` (bi-encoder `BAAI/bge-small-en-v1.5` vectors served from the knowledge store, cross-encoder `cross-encoder/ms-marco-MiniLM-L-6-v2` rerank) against the default `builtin` backend (LSA dense + hand-weighted rerank). Abstention stays on the builtin signals in both, and no threshold, weight, synonym or prompt is changed for this comparison.
- **Frozen split:** `eval/retrieval_bench_v2.jsonl` is split in half by SHA-256 of `query_id` (`eval/retrieval_eval.split_queries`): `tune` (49 queries, 11 unanswerable) and `test` (61 queries, 11 unanswerable). Anything adjusted for the neural backend may be adjusted on `tune` only; the decision is read on `test` once.
- **Command:** `python -m src.cli retrieval-bench --report --split test --backend neural`, then the same with `--backend builtin`, both on the same corpus version. Record the model fingerprints (`embedding_revision` pinned) in the experiment log.
- **Decision rule (pipeline `hybrid_rrf_rerank`):** neural becomes the deployed default only if, on `test`, Hit@1 and Recall@5 are not lower than builtin by more than the paired 95% bootstrap CI allows (the CI of neural − builtin has an upper bound >= 0 and a lower bound > -0.05), and abstention F1 is not lower. Latency p95 is reported, not gated. Otherwise neural stays opt-in and the report says so.
- **Also reported:** the same comparison on `all` (110 queries), clearly labelled as including the tuning half; `retrieval_held_out_nl.jsonl` once, after the decision, without further changes.
- **Not yet run:** the neural models are not installed in the environment where this amendment was written; no neural result exists at the time of writing.

## Amendment 2026-12-03b (RAG Phase 6: retrieval contract 2 and the re-baseline)

- **What changed (all intended to change outputs):** (1) the legacy corpus is kept as authored: the category guidance that `corpus_enrichment.py` appended to 139 of 167 passages to reach 100 words (text that was not from the cited source, RAG audit R-02) is removed, `MIN_WORDS` is 50, IDs and metadata are unchanged; (2) every clause in `search_regulations` / `get_clause_by_id` output carries provenance (`clause_number`, `doc_id`, `doc_version`, `locator`, `source_format`, `content_sha256`), and every search result carries `evidence_status` (`sufficient` / `partial` / `no_relevant_evidence`), `backend` and `kb_version`; (3) a query that is mainly a clause reference ("Rule 3 PMLR") is answered by the referenced clauses first and is not abstained on (`src/mcp_servers/retrieval_query.py`); (4) BM25 counts a repeated query word once; (5) the `;` decomposition weights moved to `retrieval.decomposition_weights` (values unchanged) and the `decompose` field description no longer claims `and` splitting.
- **Reranker decision:** on the frozen `test` half (61 queries) the builtin hand-weighted reranker showed no gain over plain RRF (Hit@1 0.92 vs 0.90, Recall@5 0.910 vs 0.917, every paired 95% CI includes 0). The plan's rule would switch the builtin default to `hybrid_rrf`; the project owner chose to keep `hybrid_rrf_rerank` because the guide's minimum bar requires a reranker and the cross-encoder is not yet validated. This comparison is not blind: the all-query version had been seen in Phase 1. After the re-baseline the picture changed: on all 110 queries the reranker raises Hit@1 by +0.045 (paired 95% CI +0.011 to +0.091); on the test half by +0.06 (CI 0.00 to +0.14, inconclusive).
- **A change that was reverted before the re-baseline:** promoting clause matches in every query (and lifting abstention whenever a reference matched) cost the rule engine 14 held-out cases and C0 one: the agents' own case queries embed references ("… layering PMLA Section 3 …", "… RBI Para 35") and the forced matches displaced the passages their verifier categories need. Matching now applies only to reference-centric queries (at most 4 other content words). With that, held-out accuracy is unchanged.
- **Re-baselined results (offline, deterministic):** held-out E1 (192 cases): `c0_fixed` and `rule_engine` disposition accuracy `0.995` (unchanged), false-close rate `0.0` (unchanged), macro-F1 unchanged; evidence precision `0.731 -> 0.743` (C0) and `0.904 -> 0.915` (rule engine), the only metric changes. golden_v2 `fresh_holdout`: accuracy unchanged; C0 citation validity `0.967 -> 0.992`. E2 security: unchanged. Retrieval v2, all 110 queries, default `hybrid_rrf_rerank`: Hit@1 `0.909` (unchanged), Recall@5 `0.915 -> 0.922`, MRR `0.938 -> 0.937`, abstention precision `1.000 -> 0.955`, abstention recall `0.909 -> 0.955`. Abstention thresholds were calibrated on the padded corpus and were deliberately not retuned. `eval/baselines/deterministic_held_out.json` was re-recorded (`python -m eval.verify_gates --rebaseline-deterministic`) and the deterministic bundle regenerated (`python -m eval.run_replay_suite --deterministic-only`).
- **Not re-baselined yet (needs the local LLM):** the tool schema and every tool result the LLM sees changed, so `eval/cassettes/e1_smoke_v3_10.jsonl` and `eval/cassettes/e1_smoke_10.jsonl` no longer replay, and `eval/replay_bundle/e1_smoke_summary.json` / `e1_smoke_v2_summary.json` still hold the pre-Phase-6 results. To finish: record each smoke set into a new cassette (`python -m eval.run_eval --config E1 --split dev --limit 10 --seed 42 --llm record --cassette <new file>`, then the same with `--split v2_dev`), check that replaying it reproduces the recording, install it over the old cassette, run `python -m eval.verify_gates --rebaseline-smoke`, then `make replay` and `make catalogue`. Report the new C1/C2 smoke numbers next to the old ones.

## Amendment 2026-12-03c (RAG Phase 7: official documents and Retrieval Benchmark v3, fixed before any of it runs)

- **Sources:** seven official documents (RBI KYC Master Direction, PML Rules 2005, PMLA 2002, FIU-IND alert indicators, FATF Recommendations, RBI payment aggregator guidelines, Chit Funds Act) have committed sidecars in `data/knowledge/sources/`. A teammate downloads each file, checks the licence allows local use, never commits it, fills `retrieved_on`, `version` and `sha256`, and runs `kb ingest`. A document that cannot be obtained (the FIU-IND indicators may not be public) is left out and reported as missing.
- **Benchmark v3 (`eval/build_retrieval_bench_v3.py`):** at least 60 questions written by a teammate who has not read the corpus and does not tune retrieval, with a mix of `paraphrase`, `multi_part`, `exact_clause` and about 20% `unanswerable`. Candidates are pooled from all four pipelines at depth 10 against the knowledge base as published at labelling time, and shown to two annotators in different shuffled orders, without ranks or pipelines. Each annotator labels alone. Cohen's kappa is reported (target >= 0.6); disagreements are adjudicated by a third person, or by the two annotators together, and recorded in `adjudication.csv`. The bench is frozen once written; no retrieval setting is tuned on it. Pooling favours the pipelines that produced the pool, which is reported as a limit.
- **Order of measurements:** (1) the neural-vs-builtin decision of amendment 2026-12-03 on bench v2 `test`; (2) bench v3 on the decided default, once; (3) the table ablation below; (4) `retrieval_held_out_nl.jsonl` once, after (1), with no change afterwards. Every run records the knowledge-base version (`kb status`).
- **Table ablation:** after ingesting the RBI Master Direction from HTML, `retrieval.kb.table_mode: rows` (table rows chunked under their repeated header, the default) against `text` (rows as plain paragraphs), each re-ingested into its own version, on the bench v3 questions whose labelled passages include a table chunk. Reported, not used to tune.
- **Withdrawing the legacy corpus (`LEGACYV2`):** its 20 internal SOP passages must first move to their own `jsonl_passages` source (their IDs unchanged), because the deterministic modes cite them. The paraphrased regulations are then withdrawn (`withdrawn: true`) only if, with the official documents ingested, the deterministic held-out E1 disposition accuracy and false-close rate do not get worse; otherwise both stay, and the report says which passages are paraphrases (`human_verified: false`).
- **Not yet run:** no official document has been downloaded and no query written at the time of this amendment.
