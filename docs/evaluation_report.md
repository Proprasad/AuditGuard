# AuditGuard v3 — Reproducible Evaluation Report

> Generated automatically from computed JSON summaries by `eval/report.py` (`make replay` / `make report`). No metrics in this file are hand-typed.

## Artifact Provenance (Zero Hand-Typed Numbers)

Every quantitative value in this report was generated programmatically by `python -m eval.report` from the verified JSON artifacts listed below:

| Artifact | Path | SHA-256 (prefix) |
|---|---|---|
| E1 Offline Replay Smoke, golden_v3_sg (10 dev, all 4 modes) | `eval/replay_bundle/e1_smoke_summary.json` | `48282bc8f2340fe8` |
| E1 Deterministic Held-Out, golden_v3_sg (192 + 32 challenge) | `eval/replay_bundle/e1_held_out_det_summary.json` | `559e040680b8106b` |
| Legacy golden_v2: E1 Clean Fresh Hold-Out, offline (120, all 4 modes) | `eval/replay_bundle/e1_fresh_holdout_det_summary.json` | `c3d71ff659510638` |
| Legacy golden_v2: E1 Fresh Hold-Out, live Qwen (30; archived, C1 prompt 2.2.0) | `eval/replay_bundle/e1_fresh_holdout_llm_archived_summary.json` | `a8a5853d44a4465f` |
| Legacy golden_v2: E1 Offline Replay Smoke (10 v2_dev, all 4 modes) | `eval/replay_bundle/e1_smoke_v2_summary.json` | `de0e6f80efdfb515` |
| E2 Red-Team v2 Security Suite | `eval/replay_bundle/e2_security_summary.json` | `1abd2d9d9c514a5b` |
| Retrieval v2 Benchmark (110 queries) | `eval/replay_bundle/retrieval_v2_summary.json` | `5e2d0c9beedf5547` |
| Phase 4 Judge Calibration Status | `eval/replay_bundle/calibration_status.json` | `945d4a2e67ea1f3b` |

## Which Results Are Clean

Primary dataset (2026-12-01): `golden_v3_sg`, 320 scatter-gather cases built from Kaggle IBM AMLworld SCATTER-GATHER attempts (96 dev / 192 held-out / 32 challenge; `data/generator_v3/import_xlsx.py`). Nothing was tuned on it, so its held-out and challenge sections are clean. Caveat: in this dataset the root account's KYC alone separates the binary labels (every `escalate_str` root is unregistered, every `close_benign` root is registered, and every HIGH-risk root is `escalate_str`), so its accuracies overstate how hard the task is.

Legacy dataset: `golden_v2`. On 2026-11-30 every mode was tuned on all its labeled cases, held-out included (`docs/preregistration.md`, amendment of that date), so its `held_out`, `challenge` and `coverage_expansion` results measure fit, not generalisation. Its `fresh_holdout` split (`eval/build_fresh_holdout_v2.py`, an unused seed) was generated after that tuning and is clean. Its live-Qwen section is an archived result of C1 prompt 2.2.0 (before the 2026-12-01 tuning): that cassette no longer replays with the current code, so the section is kept as recorded, not regenerated.

## AuditGuard Experiment `E1` Report

- **Split:** `dev` (`n=10` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_smoke`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 100.0% [72.2%, 100.0%] | 1.000 | 0.0000 [0.0000, 0.0000] | 0.0% [0.0%, 43.4%] | 39.9% | 70.1% |
| `c1_single` | `replay` | 30.0% [10.8%, 60.3%] | 0.265 | 1.4000 [0.8000, 2.0000] | 0.0% [0.0%, 43.4%] | 36.8% | 73.8% |
| `c2_multi` | `replay` | 80.0% [49.0%, 94.3%] | 0.722 | 0.4000 [0.0000, 1.0000] | 0.0% [0.0%, 43.4%] | 21.0% | 59.3% |
| `rule_engine` | `deterministic` | 100.0% [72.2%, 100.0%] | 1.000 | 0.0000 [0.0000, 0.0000] | 0.0% [0.0%, 43.4%] | 22.7% | 86.8% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.31s / 0.96s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 0.0% | 0.0% | 10.60% | 100.0% | \$0.0000 / \$0.0000 | 0.47s / 0.48s | 15.0 / 15.0 | 11.38% |
| `c2_multi` | 50.0% | 50.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.47s / 0.68s | 12.5 / 14.6 | 35.33% |
| `rule_engine` | 50.0% | 50.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.39s / 0.48s | 13.5 / 15.0 | 0.00% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c0_fixed vs c1_single` | +0.7000 [+0.4000, +1.0000] | `a_outperforms_b` | 0.0156 | -1.4000 [-2.0000, -0.8000] | `a_outperforms_b` | -1.449 |
| `c0_fixed vs c2_multi` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.4000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `rule_engine vs c1_single` | +0.7000 [+0.4000, +1.0000] | `a_outperforms_b` | 0.0156 | -1.4000 [-2.0000, -0.8000] | `a_outperforms_b` | -1.449 |
| `rule_engine vs c2_multi` | +0.2000 [+0.0000, +0.5000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.4000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.474 |
| `c1_single vs c2_multi` | -0.5000 [-0.8000, -0.2000] | `b_outperforms_a` | 0.0625 | +1.0000 [+0.4000, +1.6000] | `b_outperforms_a` | +0.949 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 87.5% | 100.0% |
| `memo_keyword_nb` | 95.8% | 100.0% |
| `root_kyc_tree` | 87.5% | 100.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `benign_lookalike` | 100.0% / 0.00 | 0.0% / 2.00 | 50.0% / 1.00 | 100.0% / 0.00 |
| `cross_border_layering` | 100.0% / 0.00 | 0.0% / 2.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 100.0% / 0.00 | 66.7% / 0.67 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 0.0% / 2.00 | 100.0% / 0.00 | 100.0% / 0.00 |
## AuditGuard Experiment `E1_HELD_OUT_DET` Report

- **Split:** `held_out` (`n=192` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_held_out_det`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 99.5% [97.1%, 99.9%] | 0.988 | 0.0104 [0.0000, 0.0349] | 0.0% [0.0%, 4.6%] | 44.1% | 74.3% |
| `rule_engine` | `deterministic` | 99.5% [97.1%, 99.9%] | 0.988 | 0.0104 [0.0000, 0.0349] | 0.0% [0.0%, 4.6%] | 24.0% | 91.5% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.28s / 0.33s | 13.0 / 13.0 | 0.00% |
| `rule_engine` | 57.7% | 35.8% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.34s / 0.46s | 12.0 / 15.0 | 0.00% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |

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
| `benign_lookalike` | 100.0% / 0.00 | 100.0% / 0.00 |
| `cross_border_layering` | 100.0% / 0.00 | 100.0% / 0.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 97.5% / 0.05 | 97.5% / 0.05 |
| `layering_benign_cover` | 100.0% / 0.00 | 100.0% / 0.00 |
| `pep_layering` | 100.0% / 0.00 | 100.0% / 0.00 |
| `sanctions` | 100.0% / 0.00 | 100.0% / 0.00 |

### 6. Adversarial Challenge Slice (`30` Cases)

| Configuration | Accuracy (95% CI) | Weighted Error Cost (95% CI) | False-Close Rate |
|---|---|---|---|
| `c0_fixed` | 100.0% [89.3%, 100.0%] | 0.0000 [0.0000, 0.0000] | 0.0% |
| `rule_engine` | 100.0% [89.3%, 100.0%] | 0.0000 [0.0000, 0.0000] | 0.0% |
## Legacy Dataset: golden_v2

### AuditGuard Experiment `E1` Report

- **Split:** `fresh_holdout` (`n=120` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_fresh_holdout_offline`

#### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 78.3% [70.1%, 84.8%] | 0.760 | 0.4083 [0.1761, 0.7222] | 3.8% [1.1%, 13.0%] | 24.8% | 73.5% |
| `c1_single` | `offline (rule_engine fallback, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 96.2% |
| `c2_multi` | `offline (deterministic C2 specialists, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 100.0% |
| `rule_engine` | `deterministic` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 96.2% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 99.2% | \$0.0000 / \$0.0000 | 0.28s / 0.33s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.43s / 0.49s | 15.0 / 15.0 | 0.23% |
| `c2_multi` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.48s / 0.54s | 15.0 / 15.0 | 0.23% |
| `rule_engine` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.43s / 0.48s | 15.0 / 15.0 | 0.23% |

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
| `c0_fixed` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 26.9% | 70.7% |
| `c1_single` | `replay` | 50.0% [23.7%, 76.3%] | 0.398 | 0.7000 [0.2727, 1.1818] | 0.0% [0.0%, 43.4%] | 24.2% | 60.2% |
| `c2_multi` | `replay` | 60.0% [31.3%, 83.2%] | 0.509 | 0.8000 [0.2222, 1.5000] | 0.0% [0.0%, 43.4%] | 20.1% | 52.0% |
| `rule_engine` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 22.3% | 96.6% |

#### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.28s / 0.29s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 0.0% | 0.0% | 2.40% | 100.0% | \$0.0000 / \$0.0000 | 0.43s / 0.44s | 15.0 / 15.0 | 15.29% |
| `c2_multi` | 20.0% | 100.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.65s / 0.70s | 14.0 / 14.6 | 35.67% |
| `rule_engine` | 100.0% | 80.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.46s / 0.50s | 15.0 / 15.0 | 0.00% |

#### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c0_fixed vs c1_single` | +0.4000 [+0.1111, +0.7273] | `a_outperforms_b` | 0.1250 | -0.5000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.514 |
| `c0_fixed vs c2_multi` | +0.3000 [+0.0769, +0.6000] | `a_outperforms_b` | 0.2500 | -0.6000 [-1.2000, -0.1538] | `a_outperforms_b` | -0.621 |
| `rule_engine vs c1_single` | +0.4000 [+0.1111, +0.7273] | `a_outperforms_b` | 0.1250 | -0.5000 [-1.0000, +0.0000] | `inconclusive_ci_includes_zero` | -0.514 |
| `rule_engine vs c2_multi` | +0.3000 [+0.0769, +0.6000] | `a_outperforms_b` | 0.2500 | -0.6000 [-1.2000, -0.1538] | `a_outperforms_b` | -0.621 |
| `c1_single vs c2_multi` | -0.1000 [-0.5000, +0.2224] | `inconclusive_ci_includes_zero` | 1.0000 | -0.1000 [-0.7000, +0.4000] | `inconclusive_ci_includes_zero` | -0.114 |

#### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 70.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |
| `root_kyc_tree` | 81.7% | 90.0% |

#### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 66.7% / 0.67 | 0.0% / 1.00 | 66.7% / 0.67 | 66.7% / 0.67 |
| `layering` | 100.0% / 0.00 | 0.0% / 2.00 | 0.0% / 2.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 66.7% / 0.67 | 33.3% / 1.33 | 100.0% / 0.00 |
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
- **Retrieval Backend:** `builtin`
- **Configured Default Pipeline:** `hybrid_rrf_rerank`
- **Empirical Best Pipeline (Hit@1 -> nDCG@5 -> MRR):** `hybrid_rrf_rerank`
- **Default >= BM25 on Hit@1:** `True`
- **Metrics:** Hit@k = share of answerable queries with a relevant passage in the top k; Recall@k = |relevant ∩ top k| / |relevant| (standard). Reports before 2026-12-03 labelled Hit@1 as "Recall@1". Latency is per in-process `search_regulations` call and depends on the machine.

| Pipeline | Hit@1 | Recall@1 | Recall@3 | Recall@5 | Hit@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.864 | 0.504 | 0.805 | 0.888 | 0.955 | 0.901 | 0.849 | 0.875 | 0.955 | 0.913 | 0.57 | 0.68 |
| `dense_only` | 0.830 | 0.475 | 0.803 | 0.839 | 0.886 | 0.856 | 0.819 | 0.667 | 0.909 | 0.769 | 0.54 | 0.64 |
| `hybrid_rrf` | 0.864 | 0.508 | 0.860 | 0.922 | 0.977 | 0.914 | 0.881 | 0.955 | 0.955 | 0.955 | 0.55 | 0.66 |
| `hybrid_rrf_rerank` **(default)** | 0.909 | 0.538 | 0.847 | 0.922 | 0.977 | 0.937 | 0.891 | 0.955 | 0.955 | 0.955 | 0.75 | 0.86 |

Paired bootstrap 95% CIs (unit: query, 2000 resamples, seed 1234):

| A | B | Metric | A − B | 95% CI | CI excludes 0 |
|---|---|---|---:|---|---|
| `bm25_only` | `dense_only` | hit_at_1 | +0.0341 | [-0.0455, +0.1136] | no |
| `bm25_only` | `dense_only` | recall_at_5 | +0.0492 | [-0.0095, +0.1117] | no |
| `bm25_only` | `dense_only` | ndcg_at_5 | +0.0308 | [-0.0227, +0.0914] | no |
| `bm25_only` | `hybrid_rrf` | hit_at_1 | +0.0000 | [-0.0568, +0.0568] | no |
| `bm25_only` | `hybrid_rrf` | recall_at_5 | -0.0341 | [-0.0720, -0.0019] | yes |
| `bm25_only` | `hybrid_rrf` | ndcg_at_5 | -0.0316 | [-0.0684, -0.0014] | yes |
| `bm25_only` | `hybrid_rrf_rerank` | hit_at_1 | -0.0455 | [-0.0909, -0.0114] | yes |
| `bm25_only` | `hybrid_rrf_rerank` | recall_at_5 | -0.0341 | [-0.0720, -0.0019] | yes |
| `bm25_only` | `hybrid_rrf_rerank` | ndcg_at_5 | -0.0417 | [-0.0780, -0.0105] | yes |
| `dense_only` | `hybrid_rrf` | hit_at_1 | -0.0341 | [-0.1023, +0.0341] | no |
| `dense_only` | `hybrid_rrf` | recall_at_5 | -0.0833 | [-0.1515, -0.0227] | yes |
| `dense_only` | `hybrid_rrf` | ndcg_at_5 | -0.0624 | [-0.1208, -0.0128] | yes |
| `dense_only` | `hybrid_rrf_rerank` | hit_at_1 | -0.0795 | [-0.1591, -0.0114] | yes |
| `dense_only` | `hybrid_rrf_rerank` | recall_at_5 | -0.0833 | [-0.1515, -0.0227] | yes |
| `dense_only` | `hybrid_rrf_rerank` | ndcg_at_5 | -0.0725 | [-0.1334, -0.0195] | yes |
| `hybrid_rrf` | `hybrid_rrf_rerank` | hit_at_1 | -0.0455 | [-0.0909, -0.0114] | yes |
| `hybrid_rrf` | `hybrid_rrf_rerank` | recall_at_5 | +0.0000 | [+0.0000, +0.0000] | no |
| `hybrid_rrf` | `hybrid_rrf_rerank` | ndcg_at_5 | -0.0101 | [-0.0239, +0.0017] | no |

## Cross-Family LLM Judge & Human Calibration Status

- **Calibration Status:** `awaiting_human_annotations`
- **Judge Model:** `gemma-4-e2b-it-OptiQ-4bit` (cross-family verified: `True`)
- **Stratified Blinded Packet:** `60` worksheets (`20` dev, `40` held-out)
- **Annotator Rows Completed:** annotator_1=`0`, annotator_2=`0`

## Limitations & Pending `[HUMAN]` Sign-Offs

1. **Synthetic Datasets (`golden_v3_sg`, legacy `golden_v2`):** `golden_v3_sg` maps Kaggle IBM AMLworld scatter-gather attempts (topology, timing, currencies) onto synthetic Indian KYC, banks and illustrative fixed FX rates; `golden_v2` is parametrically synthesized. Metrics measure behavior on these synthetic benchmarks rather than live bank production traffic.
2. **Pending Independent Human Annotations (`[HUMAN]`):** The 40-case dev adjudication templates (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and the 60-worksheet judge calibration templates (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) are intentionally empty until completed independently by human compliance annotators; judge-human Cohen's kappa is NOT claimed until those templates are populated.
3. **Pending Statutory Numbering Sign-Off (`[HUMAN]`):** All regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` pending verification against official Gazette of India / RBI / FIU-IND / FATF originals (`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).
4. **Keyless Replay Scope vs Full Live LLM Matrix:** `make replay` reproduces the recorded 10-case `golden_v3_sg` dev E1 LLM cassette (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`), the full 192-case `held_out` + 32-case `challenge` deterministic E1 baselines, the full E2 red-team v2 security suite, and the full 110-query Retrieval v2 benchmark without API keys. It also replays the legacy `golden_v2` 10-case `v2_dev` smoke cassette; the 30-case `fresh_holdout` live result is archived (C1 prompt 2.2.0). All LLM roles default to the local `Qwen3.5-9B-OptiQ-4bit`, and the judge to the local `gemma-4-e2b-it-OptiQ-4bit` (cross-family). Full held-out x 3-repeat live LLM E1/E3/E4 sweeps need a local server and several days.
5. **Dense Retriever Backend:** The default `builtin` backend is not a neural model: its dense score is an LSA projection (SVD of word + character 3/4-gram + domain concept TF-IDF features) blended with a sparse subword cosine, and its reranker is a hand-weighted formula. The opt-in `neural` backend uses the `retrieval.embedding_model` bi-encoder and `retrieval.reranker_model` cross-encoder (`[rag]` extra); when it is configured but unavailable, searches fail with `KB_BACKEND_UNAVAILABLE` instead of silently using the builtin path.
