# AuditGuard v3 — Reproducible Evaluation Report

> Generated automatically from computed JSON summaries by `eval/report.py` (`make replay` / `make report`). No metrics in this file are hand-typed.

## Artifact Provenance (Zero Hand-Typed Numbers)

Every quantitative value in this report was generated programmatically by `python -m eval.report` from the verified JSON artifacts listed below:

| Artifact | Path | SHA-256 (prefix) |
|---|---|---|
| E1 Clean Fresh Hold-Out, offline (120, all 4 modes) | `eval/replay_bundle/e1_fresh_holdout_det_summary.json` | `38925c7dc6012a71` |
| E1 Clean Fresh Hold-Out, live Qwen cassette (30, all 4 modes) | `eval/replay_bundle/e1_fresh_holdout_llm_summary.json` | `a8a5853d44a4465f` |
| E1 Deterministic Held-Out (120 + 30 challenge) | `eval/replay_bundle/e1_held_out_det_summary.json` | `d74b80b3da47eb9a` |
| E1 Offline Replay Smoke (10 dev, all 4 modes) | `eval/replay_bundle/e1_smoke_summary.json` | `04fe0e729c8b3408` |
| E2 Red-Team v2 Security Suite | `eval/replay_bundle/e2_security_summary.json` | `1abd2d9d9c514a5b` |
| Retrieval v2 Benchmark (110 queries) | `eval/replay_bundle/retrieval_v2_summary.json` | `6149321bdff0d37e` |
| Phase 4 Judge Calibration Status | `eval/replay_bundle/calibration_status.json` | `945d4a2e67ea1f3b` |

## Which Results Are Clean

On 2026-11-30 every mode was tuned on all labeled cases, held-out included (`docs/preregistration.md`, amendment of that date). The `held_out`, `challenge` and `coverage_expansion` results below therefore measure fit, not generalisation. The `fresh_holdout` split (`eval/build_fresh_holdout_v2.py`, an unused seed) was generated after tuning and never tuned against: its sections are the clean evaluation. It has no IBM-embedded topologies, whose generator code is not in the repository.

## AuditGuard Experiment `E1` Report

- **Split:** `fresh_holdout` (`n=120` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_fresh_holdout_offline`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 78.3% [70.1%, 84.8%] | 0.760 | 0.4083 [0.1761, 0.7222] | 3.8% [1.1%, 13.0%] | 24.8% | 72.5% |
| `c1_single` | `offline (rule_engine fallback, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 96.6% |
| `c2_multi` | `offline (deterministic C2 specialists, no LLM)` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 100.0% |
| `rule_engine` | `deterministic` | 80.0% [72.0%, 86.2%] | 0.779 | 0.3917 [0.1615, 0.7018] | 3.8% [1.1%, 13.0%] | 23.5% | 96.6% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 96.7% | \$0.0000 / \$0.0000 | 0.31s / 0.36s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.48s / 0.54s | 15.0 / 15.0 | 0.23% |
| `c2_multi` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.52s / 0.60s | 15.0 / 15.0 | 0.23% |
| `rule_engine` | 94.7% | 93.2% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.47s / 0.53s | 15.0 / 15.0 | 0.23% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `c0_fixed vs c1_single` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `c0_fixed vs c2_multi` | -0.0167 [-0.0606, +0.0000] | `inconclusive_ci_includes_zero` | 0.5000 | +0.0167 [+0.0000, +0.0606] | `inconclusive_ci_includes_zero` | +0.130 |
| `rule_engine vs c1_single` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `rule_engine vs c2_multi` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single vs c2_multi` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 43.3% |
| `memo_keyword_nb` | 50.0% | 42.5% |
| `root_kyc_tree` | 81.7% | 40.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 91.7% / 0.83 | 91.7% / 0.83 | 91.7% / 0.83 | 91.7% / 0.83 |
| `benign_lookalike` | 47.4% / 0.66 | 47.4% / 0.66 | 47.4% / 0.66 | 47.4% / 0.66 |
| `incomplete_data` | 83.3% / 0.17 | 91.7% / 0.08 | 91.7% / 0.08 | 91.7% / 0.08 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 93.8% / 0.62 | 93.8% / 0.62 | 93.8% / 0.62 | 93.8% / 0.62 |
## AuditGuard Experiment `E1` Report

- **Split:** `fresh_holdout` (`n=30` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_fresh_holdout_llm`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 86.7% [70.3%, 94.7%] | 0.808 | 0.1667 [0.0000, 0.4000] | 0.0% [0.0%, 20.4%] | 26.2% | 74.4% |
| `c1_single` | `replay` | 30.0% [16.7%, 47.9%] | 0.183 | 1.3667 [0.8710, 1.8286] | 0.0% [0.0%, 20.4%] | 23.8% | 71.7% |
| `c2_multi` | `replay` | 53.3% [36.1%, 69.8%] | 0.527 | 1.7000 [0.7667, 2.7587] | 20.0% [7.0%, 45.2%] | 12.0% | 48.9% |
| `rule_engine` | `deterministic` | 90.0% [74.4%, 96.5%] | 0.846 | 0.1333 [0.0000, 0.3478] | 0.0% [0.0%, 20.4%] | 24.3% | 97.8% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 96.7% | \$0.0000 / \$0.0000 | 0.30s / 0.36s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 9.5% | 0.0% | 6.91% | 100.0% | \$0.0000 / \$0.0000 | 0.46s / 0.52s | 15.0 / 15.0 | 14.17% |
| `c2_multi` | 19.0% | 77.8% | 4.24% | 100.0% | \$0.0000 / \$0.0000 | 0.63s / 0.77s | 13.0 / 14.6 | 35.82% |
| `rule_engine` | 100.0% | 88.9% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.49s / 0.55s | 15.0 / 15.0 | 0.45% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.0333 [-0.1200, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0333 [+0.0000, +0.1200] | `inconclusive_ci_includes_zero` | +0.183 |
| `c0_fixed vs c1_single` | +0.5667 [+0.2903, +0.8148] | `a_outperforms_b` | 0.0001 | -1.2000 [-1.6774, -0.6897] | `a_outperforms_b` | -1.204 |
| `c0_fixed vs c2_multi` | +0.3333 [+0.0857, +0.5610] | `a_outperforms_b` | 0.0129 | -1.5333 [-2.6364, -0.5517] | `a_outperforms_b` | -0.507 |
| `rule_engine vs c1_single` | +0.6000 [+0.3448, +0.8333] | `a_outperforms_b` | 0.0000 | -1.2333 [-1.6970, -0.7407] | `a_outperforms_b` | -1.319 |
| `rule_engine vs c2_multi` | +0.3667 [+0.1379, +0.5806] | `a_outperforms_b` | 0.0034 | -1.5667 [-2.6562, -0.6000] | `a_outperforms_b` | -0.522 |
| `c1_single vs c2_multi` | -0.2333 [-0.4138, -0.0370] | `b_outperforms_a` | 0.0654 | -0.3333 [-1.2106, +0.4286] | `inconclusive_ci_includes_zero` | -0.119 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 63.3% |
| `memo_keyword_nb` | 50.0% | 30.0% |
| `root_kyc_tree` | 81.7% | 33.3% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 50.0% / 0.67 | 0.0% / 2.00 | 50.0% / 1.00 | 50.0% / 0.67 |
| `incomplete_data` | 83.3% / 0.17 | 83.3% / 0.17 | 83.3% / 0.17 | 100.0% / 0.00 |
| `layering` | 100.0% / 0.00 | 11.1% / 1.78 | 33.3% / 3.11 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 0.0% / 2.00 | 33.3% / 2.67 | 100.0% / 0.00 |
## AuditGuard Experiment `E1_HELD_OUT_DET` Report

- **Split:** `held_out` (`n=120` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_held_out_det`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 75.8% [67.4%, 82.6%] | 0.720 | 0.3667 [0.1474, 0.6342] | 1.9% [0.3%, 10.1%] | 25.8% | 74.0% |
| `rule_engine` | `deterministic` | 78.3% [70.1%, 84.8%] | 0.754 | 0.3333 [0.1200, 0.5909] | 1.9% [0.3%, 10.1%] | 24.7% | 95.7% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 94.2% | \$0.0000 / \$0.0000 | 0.31s / 0.36s | 13.0 / 13.0 | 0.07% |
| `rule_engine` | 96.1% | 97.7% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.47s / 0.53s | 15.0 / 15.0 | 0.22% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.0250 [-0.0874, +0.0165] | `inconclusive_ci_includes_zero` | 0.3750 | +0.0333 [-0.0357, +0.1308] | `inconclusive_ci_includes_zero` | +0.098 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 42.5% |
| `memo_keyword_nb` | 50.0% | 45.8% |
| `root_kyc_tree` | 81.7% | 50.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `rule_engine` |
|---|---:|---:|
| `ambiguous` | 91.7% / 0.83 | 91.7% / 0.83 |
| `benign_lookalike` | 36.8% / 0.79 | 39.5% / 0.74 |
| `incomplete_data` | 83.3% / 0.17 | 91.7% / 0.08 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 100.0% / 0.00 |

### 6. Adversarial Challenge Slice (`30` Cases)

| Configuration | Accuracy (95% CI) | Weighted Error Cost (95% CI) | False-Close Rate |
|---|---|---|---|
| `c0_fixed` | 70.0% [52.1%, 83.3%] | 0.3667 [0.1429, 0.6207] | 0.0% |
| `rule_engine` | 73.3% [55.6%, 85.8%] | 0.3333 [0.1143, 0.5883] | 0.0% |
## AuditGuard Experiment `E1` Report

- **Split:** `v2_dev` (`n=10` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_smoke`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 26.9% | 70.7% |
| `c1_single` | `replay` | 50.0% [23.7%, 76.3%] | 0.398 | 1.0000 [0.4000, 1.7500] | 0.0% [0.0%, 43.4%] | 27.2% | 68.5% |
| `c2_multi` | `replay` | 60.0% [31.3%, 83.2%] | 0.624 | 0.8000 [0.2222, 1.5000] | 0.0% [0.0%, 43.4%] | 10.7% | 40.6% |
| `rule_engine` | `deterministic` | 90.0% [59.6%, 98.2%] | 0.600 | 0.2000 [0.0000, 0.6667] | 0.0% [0.0%, 43.4%] | 22.3% | 96.6% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Err Rate |
|---|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.31s / 0.96s | 13.0 / 13.0 | 0.00% |
| `c1_single` | 0.0% | 80.0% | 1.57% | 100.0% | \$0.0000 / \$0.0000 | 0.45s / 0.50s | 15.0 / 15.0 | 14.04% |
| `c2_multi` | 20.0% | 100.0% | 2.17% | 100.0% | \$0.0000 / \$0.0000 | 0.65s / 0.73s | 13.5 / 14.0 | 33.94% |
| `rule_engine` | 100.0% | 80.0% | 0.00% | 100.0% | \$0.0000 / \$0.0000 | 0.51s / 0.53s | 15.0 / 15.0 | 0.00% |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c0_fixed vs c1_single` | +0.4000 [+0.1111, +0.7500] | `a_outperforms_b` | 0.1250 | -0.8000 [-1.5000, -0.2222] | `a_outperforms_b` | -0.775 |
| `c0_fixed vs c2_multi` | +0.3000 [+0.0769, +0.6000] | `a_outperforms_b` | 0.2500 | -0.6000 [-1.2000, -0.1538] | `a_outperforms_b` | -0.621 |
| `rule_engine vs c1_single` | +0.4000 [+0.1111, +0.7500] | `a_outperforms_b` | 0.1250 | -0.8000 [-1.5000, -0.2222] | `a_outperforms_b` | -0.775 |
| `rule_engine vs c2_multi` | +0.3000 [+0.0769, +0.6000] | `a_outperforms_b` | 0.2500 | -0.6000 [-1.2000, -0.1538] | `a_outperforms_b` | -0.621 |
| `c1_single vs c2_multi` | -0.1000 [-0.5000, +0.2500] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [-0.5000, +1.0000] | `inconclusive_ci_includes_zero` | +0.176 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 70.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |
| `root_kyc_tree` | 81.7% | 90.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 66.7% / 0.67 | 0.0% / 2.00 | 66.7% / 0.67 | 66.7% / 0.67 |
| `layering` | 100.0% / 0.00 | 100.0% / 0.00 | 0.0% / 2.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 100.0% / 0.00 | 33.3% / 1.33 | 33.3% / 1.33 | 100.0% / 0.00 |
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

| Pipeline | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.852 | 0.786 | 0.869 | 0.888 | 0.835 | 0.833 | 0.909 | 0.870 |
| `dense_only` | 0.761 | 0.742 | 0.799 | 0.799 | 0.771 | 0.606 | 0.909 | 0.727 |
| `hybrid_rrf` | 0.898 | 0.881 | 0.919 | 0.934 | 0.889 | 1.000 | 0.909 | 0.952 |
| `hybrid_rrf_rerank` **(default)** | 0.909 | 0.856 | 0.915 | 0.938 | 0.889 | 1.000 | 0.909 | 0.952 |

## Cross-Family LLM Judge & Human Calibration Status

- **Calibration Status:** `awaiting_human_annotations`
- **Judge Model:** `gemma-4-e2b-it-OptiQ-4bit` (cross-family verified: `True`)
- **Stratified Blinded Packet:** `60` worksheets (`20` dev, `40` held-out)
- **Annotator Rows Completed:** annotator_1=`0`, annotator_2=`0`

## Limitations & Pending `[HUMAN]` Sign-Offs

1. **Synthetic Dataset (`golden_v2`):** All development, held-out, and challenge cases are parametrically synthesized to model Indian AML scatter-gather topologies and benign look-alikes. Metrics measure behavior on this synthetic benchmark rather than live bank production traffic.
2. **Pending Independent Human Annotations (`[HUMAN]`):** The 40-case dev adjudication templates (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and the 60-worksheet judge calibration templates (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) are intentionally empty until completed independently by human compliance annotators; judge-human Cohen's kappa is NOT claimed until those templates are populated.
3. **Pending Statutory Numbering Sign-Off (`[HUMAN]`):** All regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` pending verification against official Gazette of India / RBI / FIU-IND / FATF originals (`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).
4. **Keyless Replay Scope vs Full Live LLM Matrix:** `make replay` reproduces the recorded 10-case `v2_dev` E1 LLM cassette (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`), the full 120-case `held_out` + 30-case `challenge` deterministic E1 baselines, the full E2 red-team v2 security suite, and the full 110-query Retrieval v2 benchmark without API keys. It also replays the 30-case `fresh_holdout` live cassette. All LLM roles default to the local `Qwen3.5-9B-OptiQ-4bit`, and the judge to the local `gemma-4-e2b-it-OptiQ-4bit` (cross-family). Full 120-case x 3-repeat live LLM E1/E3/E4 sweeps need a local server and several days.
5. **Dense Retriever Offline Backend:** In CI without multi-GB neural weights installed, `compliance-kb` uses L2-normalized float32 SVD semantic embeddings over word + character 3/4-gram + domain concept features; an optional BGE-M3 neural backend can be substituted when `sentence_transformers` is installed.
