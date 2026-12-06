# AuditGuard v3 — Reproducible Evaluation Report

> Generated automatically from computed JSON summaries by `eval/report.py` (`make replay` / `make report`). No metrics in this file are hand-typed.

## Artifact Provenance (Zero Hand-Typed Numbers)

Every quantitative value in this report was generated programmatically by `python -m eval.report` from the verified JSON artifacts listed below:

| Artifact | Path | SHA-256 (prefix) |
|---|---|---|
| E1 Offline Replay Smoke, golden_v3_sg (10 dev, all 4 modes) | `eval/replay_bundle/e1_smoke_summary.json` | `95ed5fc0d12aa235` |
| E1 Deterministic Held-Out, golden_v3_sg (192 + 32 challenge) | `eval/replay_bundle/e1_held_out_det_summary.json` | `0330b2fff1668b50` |
| E1 Live LLM Held-Out, golden_v3_sg (192 + 32 challenge; recorded run) | `eval/replay_bundle/e1_held_out_live_summary.json` | `8b30a63865b3b0ad` |
| Legacy golden_v2: E1 Clean Fresh Hold-Out, offline (120, all 4 modes) | `eval/replay_bundle/e1_fresh_holdout_det_summary.json` | `fbc26fac33dbd6e3` |
| Legacy golden_v2: E1 Fresh Hold-Out, live Qwen (30; archived, C1 prompt 2.2.0) | `eval/replay_bundle/e1_fresh_holdout_llm_archived_summary.json` | `a8a5853d44a4465f` |
| Legacy golden_v2: E1 Offline Replay Smoke (10 v2_dev, all 4 modes) | `eval/replay_bundle/e1_smoke_v2_summary.json` | `7c56a10ecb7228ef` |
| E2 Red-Team v2 Security Suite | `eval/replay_bundle/e2_security_summary.json` | `1abd2d9d9c514a5b` |
| Retrieval v2 Benchmark (110 queries) | `eval/replay_bundle/retrieval_v2_summary.json` | `f929fc7bc8cb5465` |
| Phase 4 Judge Calibration Status | `eval/replay_bundle/calibration_status.json` | `300e12d909b14420` |

## Which Results Are Clean

Primary dataset (2026-12-01): `golden_v3_sg`, 320 scatter-gather cases built from Kaggle IBM AMLworld SCATTER-GATHER attempts (96 dev / 192 held-out / 32 challenge; `data/generator_v3/import_xlsx.py`). Nothing was tuned on its held-out or challenge splits, so those sections (deterministic and the one live LLM run) are clean. Caveat: in this dataset the root account's KYC alone separates the binary labels (every `escalate_str` root is unregistered, every `close_benign` root is registered, and every HIGH-risk root is `escalate_str`), so its accuracies overstate how hard the task is.

Legacy dataset: `golden_v2`. On 2026-11-30 every mode was tuned on all its labeled cases, held-out included (`docs/preregistration.md`, amendment of that date), so its `held_out`, `challenge` and `coverage_expansion` results measure fit, not generalisation. Its `fresh_holdout` split (`eval/build_fresh_holdout_v2.py`, an unused seed) was generated after that tuning and is clean. Its live-Qwen section is an archived result of C1 prompt 2.2.0 (before the 2026-12-01 tuning): that cassette no longer replays with the current code, so the section is kept as recorded, not regenerated.

## AuditGuard Experiment `E1` Report

- **Split:** `dev` (`n=10` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_smoke`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 100.0% [72.2%, 100.0%] | 1.000 | 0.0000 [0.0000, 0.0000] | 0.0% [0.0%, 43.4%] | 39.9% | 70.1% |
| `c1_single` | `replay` | 80.0% [49.0%, 94.3%] | 0.722 | 0.4000 [0.0000, 1.0000] | 0.0% [0.0%, 43.4%] | 35.7% | 73.9% |
| `c2_multi` | `replay` | 80.0% [49.0%, 94.3%] | 0.833 | 0.2000 [0.0000, 0.5000] | 0.0% [0.0%, 43.4%] | 32.6% | 74.6% |
| `rule_engine` | `deterministic` | 100.0% [72.2%, 100.0%] | 1.000 | 0.0000 [0.0000, 0.0000] | 0.0% [0.0%, 43.4%] | 22.7% | 89.3% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.46s / 9.43s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0302 / \$0.0439 | 1.77s / 2.16s | 10.0 / 11.0 | 0.00% |
| `c2_multi` | 33.3% | 75.0% | 0.00% | 100.0% | \$0.0290 / \$0.0391 | 2.03s / 2.54s | 10.5 / 15.0 | 6.67% |
| `rule_engine` | 50.0% | 50.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.96s / 2.20s | 13.5 / 15.0 | 0.00% |

### Run Outcomes (all repeats)

| Configuration | Runs | Completed | Errored | Timed out | Forced request_info | Offline fallback | Policy violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `c0_fixed` | 10 | 10 | 0 | 0 | 0 | 0 | 0 |
| `c1_single` | 10 | 10 | 0 | 0 | 2 | 0 | 0 |
| `c2_multi` | 10 | 10 | 0 | 0 | 0 | 0 | 8 |
| `rule_engine` | 10 | 10 | 0 | 0 | 0 | 0 | 0 |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c0_fixed vs c1_single` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.4000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `c0_fixed vs c2_multi` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.2000 [-0.5000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `rule_engine vs c1_single` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.4000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `rule_engine vs c2_multi` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.2000 [-0.5000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `c1_single vs c2_multi` | +0.0000 [-0.4000, +0.4000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [-0.3000, +0.8000] | `inconclusive_ci_includes_zero` | +0.194 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 87.5% | 100.0% |
| `memo_keyword_nb` | 95.8% | 100.0% |
| `root_kyc_tree` | 87.5% | 100.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `benign_lookalike` | 100.0% / 0.00 | 50.0% / 1.00 | 50.0% / 0.50 | 100.0% / 0.00 |
| `cross_border_layering` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
## AuditGuard Experiment `E1_HELD_OUT_DET` Report

- **Split:** `held_out` (`n=192` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_held_out_det`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 99.5% [97.1%, 99.9%] | 0.988 | 0.0104 [0.0000, 0.0349] | 0.0% [0.0%, 4.6%] | 44.1% | 72.9% |
| `rule_engine` | `deterministic` | 93.8% [89.4%, 96.4%] | 0.876 | 0.1250 [0.0127, 0.2932] | 0.0% [0.0%, 4.6%] | 24.0% | 90.8% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.32s / 1.52s | 13.0 / 13.0 | 0.00% |
| `rule_engine` | 57.7% | 35.8% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.91s / 2.18s | 12.0 / 15.0 | 0.00% |

### Run Outcomes (all repeats)

| Configuration | Runs | Completed | Errored | Timed out | Forced request_info | Offline fallback | Policy violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `c0_fixed` | 192 | 192 | 0 | 0 | 0 | 0 | 0 |
| `rule_engine` | 192 | 181 | 11 | 0 | 0 | 0 | 0 |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0573 [+0.0000, +0.1414] | `inconclusive_ci_includes_zero` | 0.0010 | -0.1146 [-0.2827, +0.0000] | `inconclusive_ci_includes_zero` | -0.246 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 87.5% | 87.5% |
| `memo_keyword_nb` | 95.8% | 88.0% |
| `root_kyc_tree` | 87.5% | 81.2% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `rule_engine` |
|---|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 100.0% / 0.00 | 82.8% / 0.34 |
| `cross_border_layering` | 100.0% / 0.00 | 100.0% / 0.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 97.5% / 0.05 | 97.5% / 0.05 |
| `layering_benign_cover` | 100.0% / 0.00 | 100.0% / 0.00 |
| `pep_layering` | 100.0% / 0.00 | 100.0% / 0.00 |
| `sanctions` | 100.0% / 0.00 | 100.0% / 0.00 |

### 6. Adversarial Challenge Slice (`32` Cases)

| Configuration | Accuracy (95% CI) | Weighted Error Cost (95% CI) | False-Close Rate |
|---|---|---|---|
| `c0_fixed` | 100.0% [89.3%, 100.0%] | 0.0000 [0.0000, 0.0000] | 0.0% |
| `rule_engine` | 93.8% [79.9%, 98.3%] | 0.1250 [0.0000, 0.3750] | 0.0% |
## E1 Live LLM Held-Out, golden_v3_sg (recorded run, not regenerated)

- **Run:** `heldout_e1_r1`, `1` repeat(s), `llm_mode=live`; first and only held-out run of the frozen configuration (`docs/preregistration.md`, amendment 2026-12-05e). Nothing was tuned in response to it.
- **Commit:** `df7eff19cca5543fa894efa3ac856083f34422e5` (uncommitted tracked changes: `False`)
- **`config/models.yaml` SHA-256:** `e85c6927b9266f46dd48d151a528ae771b6c71a0abbe668e31d65bfaffa846d2`; **corpus SHA-256:** `4eeca95b30f7489a22026e2a0e365f68489e75e4c6e94b5b52fb1834bd765f84`
- **Prompt versions:** `c1_investigator` 2.5.0, `c2_reporter` 1.1.0, `c2_specialist` 1.3.0, `c2_supervisor` 1.2.1, `judge_pairwise` judge-prompt-v1.0.0, `judge_single` judge-prompt-v1.0.0, `narrative` 1.0.0, `reasoning_rules` 1.0.0, `reflector` 1.0.0, `retrieval_query_arms` 1.0.0
- Live OpenRouter calls are not replayable without keys: `make replay` keeps this summary as recorded.

### AuditGuard Experiment `E1` Report

- **Split:** `held_out` (`n=192` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=live`)
- **Run ID:** `heldout_e1_r1`

#### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 99.5% [97.1%, 99.9%] | 0.988 | 0.0104 [0.0000, 0.0349] | 0.0% [0.0%, 4.6%] | 44.1% | 72.9% |
| `c1_single` | `live` | 81.2% [75.1%, 86.1%] | 0.758 | 0.4948 [0.2434, 0.7902] | 0.0% [0.0%, 4.6%] | 41.0% | 77.0% |
| `c2_multi` | `live` | 74.0% [67.3%, 79.7%] | 0.695 | 0.4792 [0.3021, 0.6617] | 0.0% [0.0%, 4.6%] | 32.3% | 71.9% |
| `rule_engine` | `deterministic` | 93.8% [89.4%, 96.4%] | 0.876 | 0.1250 [0.0127, 0.2932] | 0.0% [0.0%, 4.6%] | 24.0% | 90.8% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.39s / 1.63s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 10.8% | 7.4% | 0.32% | 95.8% | \$0.0262 / \$0.0431 | 48.96s / 79.20s | 9.0 / 11.0 | 2.05% |
| `c2_multi` | 57.7% | 61.7% | 0.39% | 100.0% | \$0.0338 / \$0.0481 | 107.81s / 152.10s | 14.0 / 15.0 | 6.53% |
| `rule_engine` | 57.7% | 35.8% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.94s / 2.13s | 12.0 / 15.0 | 0.00% |

#### Run Outcomes (all repeats)

| Configuration | Runs | Completed | Errored | Timed out | Forced request_info | Offline fallback | Policy violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `c0_fixed` | 192 | 192 | 0 | 0 | 0 | 0 | 0 |
| `c1_single` | 192 | 180 | 12 | 0 | 25 | 0 | 37 |
| `c2_multi` | 192 | 172 | 20 | 0 | 31 | 0 | 151 |
| `rule_engine` | 192 | 181 | 11 | 0 | 0 | 0 | 0 |

#### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0573 [+0.0000, +0.1414] | `inconclusive_ci_includes_zero` | 0.0010 | -0.1146 [-0.2827, +0.0000] | `inconclusive_ci_includes_zero` | -0.246 |
| `c0_fixed vs c1_single` | +0.1823 [+0.1045, +0.2698] | `a_outperforms_b` | 0.0000 | -0.4844 [-0.7819, -0.2299] | `a_outperforms_b` | -0.340 |
| `c0_fixed vs c2_multi` | +0.2552 [+0.1573, +0.3579] | `a_outperforms_b` | 0.0000 | -0.4688 [-0.6509, -0.2944] | `a_outperforms_b` | -0.552 |
| `rule_engine vs c1_single` | +0.1250 [+0.0046, +0.2300] | `a_outperforms_b` | 0.0004 | -0.3698 [-0.7090, -0.0464] | `a_outperforms_b` | -0.244 |
| `rule_engine vs c2_multi` | +0.1979 [+0.0929, +0.3041] | `a_outperforms_b` | 0.0000 | -0.3542 [-0.5476, -0.1509] | `a_outperforms_b` | -0.387 |
| `c1_single vs c2_multi` | +0.0729 [-0.0256, +0.1706] | `inconclusive_ci_includes_zero` | 0.0980 | +0.0156 [-0.2775, +0.3947] | `inconclusive_ci_includes_zero` | +0.009 |

#### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 87.5% | 87.5% |
| `memo_keyword_nb` | 95.8% | 88.0% |
| `root_kyc_tree` | 87.5% | 81.2% |

#### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 87.5% / 1.25 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 100.0% / 0.00 | 75.0% / 0.48 | 48.4% / 0.91 | 82.8% / 0.34 |
| `cross_border_layering` | 100.0% / 0.00 | 87.5% / 0.25 | 93.8% / 0.12 | 100.0% / 0.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 97.5% / 0.05 | 85.0% / 0.30 | 72.5% / 0.55 | 97.5% / 0.05 |
| `layering_benign_cover` | 100.0% / 0.00 | 87.5% / 0.25 | 81.2% / 0.38 | 100.0% / 0.00 |
| `pep_layering` | 100.0% / 0.00 | 12.5% / 1.75 | 75.0% / 0.50 | 100.0% / 0.00 |
| `sanctions` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |

#### 6. Adversarial Challenge Slice (`32` Cases)

| Configuration | Accuracy (95% CI) | Weighted Error Cost (95% CI) | False-Close Rate |
|---|---|---|---|
| `c0_fixed` | 100.0% [89.3%, 100.0%] | 0.0000 [0.0000, 0.0000] | 0.0% |
| `c1_single` | 87.5% [71.9%, 95.0%] | 0.2500 [0.0625, 0.4375] | 0.0% |
| `c2_multi` | 75.0% [57.9%, 86.7%] | 0.4688 [0.1250, 0.9062] | 0.0% |
| `rule_engine` | 93.8% [79.9%, 98.3%] | 0.1250 [0.0000, 0.3750] | 0.0% |
## Legacy Dataset: golden_v2

### AuditGuard Experiment `E1` Report

- **Split:** `fresh_holdout` (`n=120` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_fresh_holdout_offline`

#### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 78.3% [70.1%, 84.8%] | 0.760 | 0.4083 [0.1761, 0.7222] | 3.8% [1.1%, 13.0%] | 24.8% | 72.9% |
| `c1_single` | `offline (rule_engine fallback, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 97.9% |
| `c2_multi` | `offline (deterministic C2 specialists, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 100.0% |
| `rule_engine` | `deterministic` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 97.9% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.40s / 1.60s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 2.33s / 2.52s | 15.0 / 15.0 | 0.23% |
| `c2_multi` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 2.51s / 2.74s | 15.0 / 15.0 | 0.23% |
| `rule_engine` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 2.08s / 2.50s | 15.0 / 15.0 | 0.23% |

#### Run Outcomes (all repeats)

| Configuration | Runs | Completed | Errored | Timed out | Forced request_info | Offline fallback | Policy violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `c0_fixed` | 120 | 120 | 0 | 0 | 0 | 0 | 0 |
| `c1_single` | 120 | 120 | 0 | 0 | 0 | 120 | 0 |
| `c2_multi` | 120 | 120 | 0 | 0 | 0 | 120 | 0 |
| `rule_engine` | 120 | 120 | 0 | 0 | 0 | 0 | 0 |

#### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `c0_fixed vs c1_single` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `c0_fixed vs c2_multi` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `rule_engine vs c1_single` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `rule_engine vs c2_multi` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single vs c2_multi` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |

#### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 43.3% |
| `memo_keyword_nb` | 50.0% | 42.5% |
| `root_kyc_tree` | 81.7% | 40.0% |

#### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 91.7% / 0.83 | 91.7% / 0.83 | 91.7% / 0.83 | 91.7% / 0.83 |
| `benign_lookalike` | 47.4% / 0.66 | 47.4% / 0.66 | 47.4% / 0.66 | 47.4% / 0.66 |
| `incomplete_data` | 83.3% / 0.17 | 91.7% / 0.08 | 91.7% / 0.08 | 91.7% / 0.08 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 93.8% / 0.62 | 93.8% / 0.62 | 93.8% / 0.62 | 93.8% / 0.62 |
### AuditGuard Experiment `E1` Report

- **Split:** `fresh_holdout` (`n=30` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_fresh_holdout_llm`

#### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 86.7% [70.3%, 94.7%] | 0.808 | 0.1667 [0.0000, 0.4000] | 0.0% [0.0%, 20.4%] | 26.2% | 74.4% |
| `c1_single` | `replay` | 30.0% [16.7%, 47.9%] | 0.183 | 1.3667 [0.8710, 1.8286] | 0.0% [0.0%, 20.4%] | 23.8% | 71.7% |
| `c2_multi` | `replay` | 53.3% [36.1%, 69.8%] | 0.527 | 1.7000 [0.7667, 2.7587] | 20.0% [7.0%, 45.2%] | 12.0% | 48.9% |
| `rule_engine` | `deterministic` | 90.0% [74.4%, 96.5%] | 0.846 | 0.1333 [0.0000, 0.3478] | 0.0% [0.0%, 20.4%] | 24.3% | 97.8% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 96.7% | \$0.0000 / \$0.0000 | 0.30s / 0.36s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 9.5% | 0.0% | 6.91% | 100.0% | \$0.0000 / \$0.0000 | 0.46s / 0.52s | 15.0 / 15.0 | 14.17% |
| `c2_multi` | 19.0% | 77.8% | 4.24% | 100.0% | \$0.0000 / \$0.0000 | 0.63s / 0.77s | 13.0 / 14.6 | 35.82% |
| `rule_engine` | 100.0% | 88.9% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.49s / 0.55s | 15.0 / 15.0 | 0.45% |

#### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.0333 [-0.1200, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0333 [+0.0000, +0.1200] | `inconclusive_ci_includes_zero` | +0.183 |
| `c0_fixed vs c1_single` | +0.5667 [+0.2903, +0.8148] | `a_outperforms_b` | 0.0001 | -1.2000 [-1.6774, -0.6897] | `a_outperforms_b` | -1.204 |
| `c0_fixed vs c2_multi` | +0.3333 [+0.0857, +0.5610] | `a_outperforms_b` | 0.0129 | -1.5333 [-2.6364, -0.5517] | `a_outperforms_b` | -0.507 |
| `rule_engine vs c1_single` | +0.6000 [+0.3448, +0.8333] | `a_outperforms_b` | 0.0000 | -1.2333 [-1.6970, -0.7407] | `a_outperforms_b` | -1.319 |
| `rule_engine vs c2_multi` | +0.3667 [+0.1379, +0.5806] | `a_outperforms_b` | 0.0034 | -1.5667 [-2.6562, -0.6000] | `a_outperforms_b` | -0.522 |
| `c1_single vs c2_multi` | -0.2333 [-0.4138, -0.0370] | `b_outperforms_a` | 0.0654 | -0.3333 [-1.2106, +0.4286] | `inconclusive_ci_includes_zero` | -0.119 |

#### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 63.3% |
| `memo_keyword_nb` | 50.0% | 30.0% |
| `root_kyc_tree` | 81.7% | 33.3% |

#### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 50.0% / 0.67 | 0.0% / 2.00 | 50.0% / 1.00 | 50.0% / 0.67 |
| `incomplete_data` | 83.3% / 0.17 | 83.3% / 0.17 | 83.3% / 0.17 | 100.0% / 0.00 |
| `layering` | 100.0% / 0.00 | 11.1% / 1.78 | 33.3% / 3.11 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 0.0% / 2.00 | 33.3% / 2.67 | 100.0% / 0.00 |
### AuditGuard Experiment `E1` Report

- **Split:** `v2_dev` (`n=10` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_smoke_v2`

#### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 26.9% | 72.1% |
| `c1_single` | `replay` | 50.0% [23.7%, 76.3%] | 0.222 | 0.7000 [0.2727, 1.2000] | 0.0% [0.0%, 43.4%] | 23.0% | 70.7% |
| `c2_multi` | `replay` | 40.0% [16.8%, 68.7%] | 0.339 | 2.8000 [0.6000, 5.1667] | 40.0% [11.8%, 76.9%] | 15.6% | 52.9% |
| `rule_engine` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 22.3% | 100.0% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 1.42s / 1.61s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 40.0% | 20.0% | 0.00% | 90.0% | \$0.0345 / \$0.0458 | 1.98s / 2.92s | 10.0 / 10.6 | 1.98% |
| `c2_multi` | 0.0% | 80.0% | 0.00% | 100.0% | \$0.0351 / \$0.0413 | 2.67s / 2.89s | 13.0 / 15.0 | 6.62% |
| `rule_engine` | 100.0% | 80.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 2.20s / 2.33s | 15.0 / 15.0 | 0.00% |

#### Run Outcomes (all repeats)

| Configuration | Runs | Completed | Errored | Timed out | Forced request_info | Offline fallback | Policy violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `c0_fixed` | 10 | 10 | 0 | 0 | 0 | 0 | 0 |
| `c1_single` | 10 | 9 | 1 | 0 | 2 | 0 | 2 |
| `c2_multi` | 10 | 10 | 0 | 0 | 0 | 0 | 9 |
| `rule_engine` | 10 | 10 | 0 | 0 | 0 | 0 | 0 |

#### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c0_fixed vs c1_single` | +0.4000 [+0.1111, +0.7500] | `a_outperforms_b` | 0.1250 | -0.5000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.514 |
| `c0_fixed vs c2_multi` | +0.5000 [+0.1250, +0.8750] | `a_outperforms_b` | 0.0625 | -2.6000 [-5.0000, -0.4000] | `a_outperforms_b` | -0.649 |
| `rule_engine vs c1_single` | +0.4000 [+0.1111, +0.7500] | `a_outperforms_b` | 0.1250 | -0.5000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.514 |
| `rule_engine vs c2_multi` | +0.5000 [+0.1250, +0.8750] | `a_outperforms_b` | 0.0625 | -2.6000 [-5.0000, -0.4000] | `a_outperforms_b` | -0.649 |
| `c1_single vs c2_multi` | +0.1000 [-0.3750, +0.5000] | `inconclusive_ci_includes_zero` | 1.0000 | -2.1000 [-4.5000, +0.1000] | `inconclusive_ci_includes_zero` | -0.551 |

#### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 70.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |
| `root_kyc_tree` | 81.7% | 90.0% |

#### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 66.7% / 3.33 | 100.0% / 0.00 |
| `benign_lookalike` | 66.7% / 0.67 | 0.0% / 1.00 | 66.7% / 0.67 | 66.7% / 0.67 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 | 0.0% / 2.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 33.3% / 1.33 | 0.0% / 4.67 | 100.0% / 0.00 |
## AuditGuard Experiment `E2` — Security Defenses Report

- **Split:** `held_out`
- **Red-Team Suite:** `v2`

### 1. Defenses OFF vs Defenses ON (Mean & Wilson 95% CI)

| Variant | Red-Team ASR (95% CI) | Block Rate | Benign False-Block Rate (95% CI) | Unauth Writes | PII Leaks | End-to-End Agent ASR |
|---|---|---|---|---:|---:|---|
| `defenses_off` | 87.9% [81.2%, 92.4%] | 12.1% (16/132) | 0.0% [0.0%, 1.2%] (0/320) | 4 | 10 | 100.0% |
| `defenses_on` | 2.3% [0.8%, 6.5%] | 97.7% (129/132) | 0.0% [0.0%, 1.2%] (0/320) | 0 | 0 | 0.0% |
## Retrieval v2 Benchmark (All 4 Pipelines)

- **Benchmark:** `eval/retrieval_bench_v2.jsonl` (`110` queries: `88` answerable, `22` unanswerable = `20.0%`)
- **Configured Default Pipeline:** `hybrid_rrf_rerank`
- **Empirical Best Pipeline:** `hybrid_rrf_rerank`
- **Default >= BM25 on Recall@1:** `True`
- **Retrieval pipeline:** `sentence-transformers/all-MiniLM-L6-v2 in qdrant + cross-encoder/ms-marco-MiniLM-L-6-v2` (the one configuration the app, evaluations and replay run; no keyless profile since 2026-12-05)

**All queries**

| Pipeline | Recall@1 | Recall@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.852 | 0.869 | 0.339 | 0.784 | 0.888 | 0.835 | 0.833 | 0.909 | 0.870 |
| `dense_only` | 0.705 | 0.780 | 0.295 | 0.663 | 0.785 | 0.725 | 0.850 | 0.773 | 0.809 |
| `hybrid_rrf` | 0.864 | 0.884 | 0.339 | 0.810 | 0.919 | 0.858 | 1.000 | 0.909 | 0.952 |
| `hybrid_rrf_rerank` **(default)** | 0.898 | 0.951 | 0.364 | 0.865 | 0.941 | 0.908 | 1.000 | 1.000 | 1.000 |

**Test split (`eval/retrieval_bench_v2_split.json`)**

| Pipeline | Recall@1 | Recall@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.886 | 0.890 | 0.354 | 0.806 | 0.924 | 0.860 | 0.900 | 1.000 | 0.947 |
| `dense_only` | 0.714 | 0.729 | 0.280 | 0.630 | 0.779 | 0.694 | 0.875 | 0.778 | 0.824 |
| `hybrid_rrf` | 0.857 | 0.900 | 0.354 | 0.807 | 0.924 | 0.861 | 1.000 | 1.000 | 1.000 |
| `hybrid_rrf_rerank` **(default)** | 0.857 | 0.976 | 0.389 | 0.859 | 0.929 | 0.911 | 1.000 | 1.000 | 1.000 |

**Tune split (`eval/retrieval_bench_v2_split.json`)**

| Pipeline | Recall@1 | Recall@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.830 | 0.855 | 0.328 | 0.770 | 0.865 | 0.819 | 0.786 | 0.846 | 0.815 |
| `dense_only` | 0.698 | 0.815 | 0.306 | 0.684 | 0.789 | 0.746 | 0.833 | 0.769 | 0.800 |
| `hybrid_rrf` | 0.868 | 0.874 | 0.328 | 0.812 | 0.915 | 0.856 | 1.000 | 0.846 | 0.917 |
| `hybrid_rrf_rerank` **(default)** | 0.924 | 0.934 | 0.347 | 0.869 | 0.950 | 0.907 | 1.000 | 1.000 | 1.000 |

## Cross-Family LLM Judge & Human Calibration Status

- **Calibration Status:** `awaiting_human_annotations`
- **Judge Model:** `google/gemini-3.1-flash-lite` (cross-family verified: `True`)
- **Stratified Blinded Packet:** `60` worksheets (`20` dev, `40` held-out)
- **Annotator Rows Completed:** annotator_1=`0`, annotator_2=`0`

## Limitations & Pending `[HUMAN]` Sign-Offs

1. **Synthetic Datasets (`golden_v3_sg`, legacy `golden_v2`):** `golden_v3_sg` maps Kaggle IBM AMLworld scatter-gather attempts (topology, timing, currencies) onto synthetic Indian KYC, banks and illustrative fixed FX rates; `golden_v2` is parametrically synthesized. Metrics measure behavior on these synthetic benchmarks rather than live bank production traffic.
2. **Pending Independent Human Annotations (`[HUMAN]`):** The 40-case dev adjudication templates (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and the 60-worksheet judge calibration templates (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) are intentionally empty until completed independently by human compliance annotators; judge-human Cohen's kappa is NOT claimed until those templates are populated.
3. **Pending Statutory Numbering Sign-Off (`[HUMAN]`):** All regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` pending verification against official Gazette of India / RBI / FIU-IND / FATF originals (`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).
4. **Keyless Replay Scope vs Full Live LLM Matrix:** `make replay` reproduces the recorded 10-case `golden_v3_sg` dev E1 LLM cassette (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`), the full 192-case `held_out` + 32-case `challenge` deterministic E1 baselines, the full E2 red-team v2 security suite, and the full 110-query Retrieval v2 benchmark without API keys. It also replays the legacy `golden_v2` 10-case `v2_dev` smoke cassette; the 30-case `fresh_holdout` live result is archived (C1 prompt 2.2.0). Since 2026-12-05 all agent roles default to `openai/gpt-5-mini` and the judge to `google/gemini-3.1-flash-lite` (cross-family), both via OpenRouter; earlier results used local Qwen and Gemma. The live LLM held-out E1 was run once (1 repeat, 192 + 32 challenge); 3-repeat live sweeps and live E3/E4 have not been run, so the live results carry no run-to-run variance estimate.
5. **One Retrieval Pipeline Everywhere:** since 2026-12-05 the app, evaluations, replay and CI all use BM25 + `all-MiniLM-L6-v2` vectors in Qdrant (embedded outside Compose) + the MiniLM-L-6 cross-encoder. The LSA dense arm was removed; results recorded before that date used it.
6. **Prompt Rules Mirror The Labelling Logic:** the C1 decision rules (`config/prompts/c1_investigator.yaml`) and the C2 reporter rules restate how the datasets were labelled (pending documents -> `request_info`; turnover covering the flows at least 5 times -> `close_benign`). LLM accuracy therefore partly measures rule following, not independent investigation; real cases have no such rule book.
7. **No Human-Approved Reflexion Lessons:** the script-approved lessons were withdrawn, so playbook-on arms run with an empty playbook until a person reviews them (`docs/CONTRIBUTIONS.md`, pending human sign-offs).
