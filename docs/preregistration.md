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

## Amendment 2026-12-05 (audit Waves 2 and 3)

- **Retrieval defaults (2026-12-04):** the cross-encoder became the default outside evaluation. Evaluations and CI pin the keyless profile, whose synonym table is now off. Choices were made on the retrieval tune split and on dev. A learned bi-encoder was measured and not adopted (`docs/audit/RAG_REVIEW.md` §11).
- **C1 prompt 2.4.0 -> 2.5.0:** the text said "top-3" lessons, but the code offers 2. That number, the turn cap and the 5x turnover rule are now filled from config and code. The decision rules are unchanged.
- **Disclosure:** the C1 and C2 decision rules restate how the datasets were labelled, so LLM accuracy partly measures rule following.
- **Reflexion lessons withdrawn:** `LES-22267B` and `LES-6B2801` were approved by a script. They are now `pending_review` and are never offered to agents. Until a person decides, E3 playbook-on arms run with an empty playbook.
- **Dev memory fixture:** `config/experiments/E3_dev_memory.yaml` compares memory on and off on dev with synthetic earlier episodes. It is not a held-out result and no person approved those episodes.
- **Smoke cassettes re-recorded once (2026-12-05):** accuracy on 10 dev cases per dataset, one run each, old -> new. v3: C1 50% -> 20%, C2 70% -> 60%. v2: C1 60% -> 50%, C2 60% -> 70%. There were no false closes. A repeat C1 run on the v3 cases with the same code and seed 43 scored 40%, so one 10-case run moves by about 20 points on its own. These runs neither show nor rule out a small C1 regression. The first recording was kept; none was re-recorded for a better score.
- **Default models changed to hosted ones (2026-12-05, project owner's request):** every agent role now uses `openai/gpt-5-mini` and the judge `google/gemini-3.1-flash-lite`, both via OpenRouter (cross-family check passes). The smoke, judge, E3 reflector and RAGAS cassettes were re-recorded once with them; the old Qwen/Gemma results stay as recorded above. Two token limits were raised first, because gpt-5 models count hidden reasoning against them and returned empty or cut-off replies: the C2 replan check (512 -> the supervisor's 4096) and the reflector (512 -> 2048).
- **gpt-5-mini smoke results (10 dev cases, one recording each):** v3: C1 60%, C2 50%. v2: C1 60%, C2 60%. No false closes. A live run on the same v3 cases the same day, before the token-limit fix, scored C1 80% and C2 70%, so these 10-case numbers again vary by 20 points between runs.

## Amendment 2026-12-05b (dense retrieval arm: MiniLM in Qdrant)

- **Change (project owner's decision, 2026-12-05):** the default semantic arm is now the `sentence-transformers/all-MiniLM-L6-v2` bi-encoder (384-d), replacing LSA (`retrieval.dense_encoder` in `config/models.yaml`). In the Compose stack its vectors are ingested into Qdrant (`qdrant-ingest` service, `scripts/ingest_corpus.py`) and searched with HNSW (`RETRIEVAL_VECTOR_STORE=qdrant`). `embedding_query_prefix` is now empty, because MiniLM takes no prefix. The Docker image bakes the model in, so containers download nothing at runtime.
- **Unchanged:** BM25, RRF (`k = 60`), the MiniLM-L-6 cross-encoder (shortlist 30, abstention below `0.13`) and decomposition. The keyless profile used by CI, `make verify`, replay and evaluations keeps LSA, so the recorded cassettes and generated reports are unchanged.
- **Known trade-off, measured before the switch** (`docs/audit/RAG_REVIEW.md` section 11, arm `R2b-minilm-l6`): retrieval test Recall@5 0.976 and nDCG@5 0.911, equal to LSA, but 4 benign v3 dev cases became `request_info` (rule engine 97.9% to 93.8%) because the commercial-verification clause dropped out of the top results. No new false closes were seen. The per-sub-query fix proposed in section 11 has not been made.
- **Consequence for reporting:** results produced with the default (non-keyless) profile after this date use MiniLM and must say so. Any held-out run with this profile is a new configuration and needs its own frozen config.
- **No fallback (2026-12-05, project owner):** with the default profile, retrieval no longer falls back. If MiniLM or the cross-encoder cannot load, `search_regulations` fails with `RetrievalBackendUnavailable`; if Qdrant is configured but unreachable or not ingested, it fails with `VectorStoreUnavailable` (metric `backend="unavailable"`, alert `RetrievalFallback`). LSA is built only when it is the configured dense arm, which is the keyless profile used by CI, replay and evaluations. Retrieval experiment arms based on the default profile now need the `[rag]` extra.

## Amendment 2026-12-05c (one retrieval pipeline everywhere: no keyless profile)

- **Change (project owner's instruction, 2026-12-05):** "Do not fall back to LSA ... ensure that Qdrant and MiniLM is used for encoding and for retrieval". The keyless profile is removed. The app, evaluations, the replay suite, CI and the tests all run the same pipeline: BM25 + `all-MiniLM-L6-v2` vectors searched in Qdrant + RRF + the MiniLM-L-6 cross-encoder (abstention below `0.13`). `retrieval_settings()` refuses any other configuration (`RetrievalConfigError`); only an explicit experiment-harness override can still measure LSA, NumPy search or the weighted reranker.
- **Qdrant outside Compose:** `QDRANT_URL` defaults to `:memory:`, Qdrant's embedded local mode (exact search, no HNSW), which compliance-kb fills from the corpus when it starts. Compose keeps the Qdrant server (HNSW). With 167 passages and `hnsw_ef = 256` both return the same candidates; a difference would show up as a replay cassette miss.
- **Consequence:** the agents' `search_regulations` results change, so every recorded cassette (E1 smoke v3 and v2, judge smoke, E3 reflexion smoke, RAGAS smoke) must be re-recorded once, and the deterministic dev and held-out baselines, replay bundle and evaluation report regenerated once. Results recorded before this amendment used the keyless (LSA) profile and stay as recorded. The amendment 2026-12-05b statement that cassettes and reports are unchanged no longer holds.
- **Known risk:** cassette keys include the retrieved passages and the cross-encoder scores (rounded to 4 decimals). Floating-point differences between machines (CI Linux x86 vs macOS arm64) could change a rounded score or a near-tied order and cause a replay miss in CI.
- **LSA code removed (project owner, 2026-12-05):** the LSA dense arm (SVD over TF-IDF + sub-word n-grams), its settings (`dense_dim`, `dense_feature_weight`, `dense_blend`), the AML synonym table that fed only it (`use_domain_concepts`; the frozen hash now covers the BM25 stopwords only, `stopwords_sha256`), its tests and the seven experiment arms that selected it were deleted. `dense_encoder` must name a sentence-transformers model; `builtin` is rejected at config load. Wave-1 arm files that did not name a dense arm now re-run on MiniLM, so their recorded results (`docs/audit/RAG_REVIEW.md`) cannot be reproduced exactly any more.
- **Re-recorded once with MiniLM (seed 42, 10 dev cases per dataset, one run each, no false closes):** v3: C0 100%, rule engine 100%, C1 90%, C2 60%. v2: C0 90%, rule engine 90%, C1 70%, C2 70%. RAGAS (judge Gemini flash-lite): C1 faithfulness 0.88, C2 0.42. Hosted cost about $0.20.
- **Deterministic held-out baseline regenerated once** (192 golden_v3_sg cases, aggregate metrics only, nothing tuned on it): C0 accuracy 99.5% (unchanged), rule engine 99.5% -> 93.8%, false-close rate 0% for both. This is the same benign-to-`request_info` shift measured on dev before the switch (RAG_REVIEW.md section 11); it is reported, not tuned away.

## Amendment 2026-12-05d (prompt rewrite, decided on dev only)

- **Change tested:** the prompts were rewritten against the ReFLECT / PERFECT checklists (role, audience, language, the meaning of `confidence_score`, format with exact keys, worked examples with synthetic IDs). Each prompt has its own version and is recorded per LLM call.
- **Method:** old against new prompts, one live run each, on all 96 golden_v3_sg dev cases with gpt-5-mini (seed 42), compared case by case (exact McNemar). Nothing was run on held-out or challenge cases.
- **C1 (c1_investigator 2.5.0 against 2.6.0):** 80/96 against 80/96 correct (13 cases each way), 2 against 2 false closes, forced finishes 9 against 13. No gain, so **2.6.0 was reverted**; C1 still runs 2.5.0.
- **C2 (c2_supervisor 1.1.0 -> 1.2.1, c2_specialist 1.2.0 -> 1.3.0, c2_reporter 1.0.0 -> 1.1.0):** 55/96 (57.3%) against **75/96 (78.1%)**; 27 cases improved and 7 got worse, exact McNemar p = 0.0008. No false closes in either run. Benign closures correct went from 2/32 to 17/32; escalations from 29/40 to 34/40; `request_info` stayed 24/24. Supervisor plans falling back to static routing went from 2 to 0, forced finishes from 18 to 12, verifier rejections from 9 to 6, and cost from $3.59 to $3.09. **Kept.**
- **Supervisor 1.2.0 was not used.** Its first run mixed replan keys into plans; 10 of 52 plans failed validation. Version 1.2.1 names the exact keys and was the version measured above.
- **Not measured, so reverted:** narrative, reasoning_rules and reflector stay at 1.0.0. None of them was called in either run.
- **Caveat:** one run per arm on the dev cases that were also used to tune the prompts and rules. The C2 gain is large and significant on dev but is not a held-out result.
- **Re-recorded afterwards:** the E1 smoke cassettes (v3, v2) and the RAGAS cassette; smoke baselines, replay bundle and report regenerated. The judge and reflexion cassettes are unchanged because their prompts are.

## Amendment 2026-12-05e (frozen configuration for the held-out E1 run)

- **Decision (project owner, 2026-12-05):** freeze the configuration tuned on golden_v3_sg dev and run E1 on held-out once (192 held-out and 32 challenge cases, all four modes, **1 repeat** instead of 3 for cost, seed 42, `--max-run-cost-usd 15`, resumable). No further tuning after held-out results are seen; any later change is a new frozen configuration.
- **Frozen configuration** (git tag `heldout-freeze-2026-12-05`; every run manifest records this fingerprint and `--resume` refuses a different one):
  - models: all agents `openai/gpt-5-mini`, judge `google/gemini-3.1-flash-lite` (OpenRouter);
  - prompts: c1_investigator 2.5.0, c2_supervisor 1.2.1, c2_specialist 1.3.0, c2_reporter 1.1.0, narrative / reasoning_rules / reflector 1.0.0, judge prompts judge-prompt-v1.0.0;
  - `config/models.yaml` sha256 `e85c6927b9266f46dd48d151a528ae771b6c71a0abbe668e31d65bfaffa846d2`;
  - regulatory corpus sha256 `4eeca95b30f7489a22026e2a0e365f68489e75e4c6e94b5b52fb1834bd765f84` (147 regulatory + 20 SOP passages, none human-verified; the SOP drafts are not adopted);
  - retrieval: BM25 + all-MiniLM-L6-v2 in Qdrant + RRF + MiniLM-L-6 cross-encoder (amendment 2026-12-05c);
  - Reflexion playbook frozen since 2026-12-04 with no approved lesson.
- **Known caveats, stated before the run:** (1) the C2 prompts were chosen on the same dev cases (amendment 2026-12-05d); (2) on the legacy v2 smoke set the new C2 closed 2 of 5 escalation cases, and the owner chose not to re-measure on more v2 cases; (3) the deterministic held-out rule engine is 93.8% with MiniLM (amendment 2026-12-05c); (4) one repeat gives no run-to-run variance estimate for the LLM modes.
- **Result (run `heldout_e1_r1`, finished 2026-12-06, commit `df7eff1`, matching fingerprint):** recorded in `eval/replay_bundle/e1_held_out_live_summary.json` and rendered in `docs/evaluation_report.md`. No configuration was changed in response. The C1 vs C2 difference is inconclusive (paired 95% CI includes 0), and both deterministic modes outperform both LLM modes under the pre-registered rule.
