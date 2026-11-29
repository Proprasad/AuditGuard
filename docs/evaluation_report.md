# AuditGuard v3 — Reproducible Evaluation Report

> Generated automatically from computed JSON summaries by `eval/report.py` (`make replay` / `make report`). No metrics in this file are hand-typed.

## Artifact Provenance (Zero Hand-Typed Numbers)

Every quantitative value in this report was generated programmatically by `python -m eval.report` from the verified JSON artifacts listed below:

| Artifact | Path | SHA-256 (prefix) |
|---|---|---|
| E1 Deterministic Held-Out (120 + 30 challenge) | `eval/replay_bundle/e1_held_out_det_summary.json` | `d9efd38954ff3064` |
| E1 Held-Out 3x Repeated LLM Comparison | `eval/replay_bundle/e1_held_out_llm_summary.json` | `524cc6dc8a44bd26` |
| E1 Offline Replay Smoke (10 dev, all 4 modes) | `eval/replay_bundle/e1_smoke_summary.json` | `78bfb12f32395cdd` |
| E2 Red-Team v2 Security Suite | `eval/replay_bundle/e2_security_summary.json` | `1abd2d9d9c514a5b` |
| E3 Held-Out Reflexion Playbook & Memory Comparison | `eval/replay_bundle/e3_reflexion_summary.json` | `dc503a281d4d61e8` |
| E4 Signature C1 Ablation Matrix | `eval/replay_bundle/e4_ablation_summary.json` | `6e38131a58fa0daa` |
| Retrieval v2 Benchmark (110 queries) | `eval/replay_bundle/retrieval_v2_summary.json` | `43069a61057388d1` |
| Phase 4 Judge Calibration Status | `eval/replay_bundle/calibration_status.json` | `300e12d909b14420` |

## AuditGuard Experiment `E1_HELD_OUT_DET` Report

- **Split:** `held_out` (`n=120` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=offline`)
- **Run ID:** `replay_e1_held_out_det`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Successes (Spread) | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 49/120 | 40.8% [32.5%, 49.8%] | 0.345 | 2.9833 [1.4634, 4.7705] | 50.0% [36.9%, 63.1%] | 7.4% | 45.4% |
| `rule_engine` | `deterministic` | 77/120 | 64.2% [55.3%, 72.2%] | 0.613 | 0.7000 [0.4454, 0.9610] | 1.9% [0.3%, 10.1%] | 24.7% | 95.7% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Policy/Verifier Blocks | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Errs (Rate) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 91.7% | 11/120 | \$0.0000 / \$0.0000 | 0.32s / 0.38s | 12.0 / 12.0 | 4 (0.28%) |
| `rule_engine` | 77.6% | 97.7% | 0.99% | 100.0% | 11/120 | \$0.0000 / \$0.0000 | 0.55s / 0.61s | 15.0 / 15.0 | 4 (0.22%) |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.2333 [-0.4375, -0.0331] | `b_outperforms_a` | 0.0000 | +2.2833 [+0.8279, +4.0180] | `b_outperforms_a` | +0.580 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 42.5% |
| `memo_keyword_nb` | 50.0% | 45.8% |
| `root_kyc_tree` | 81.7% | 50.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `rule_engine` |
|---|---:|---:|
| `ambiguous` | 50.0% / 5.00 | 91.7% / 0.83 |
| `benign_lookalike` | 52.6% / 0.95 | 31.6% / 1.11 |
| `incomplete_data` | 95.8% / 0.42 | 100.0% / 0.00 |
| `layering` | 0.0% / 3.60 | 63.3% / 0.73 |
| `layering_benign_cover` | 0.0% / 9.00 | 68.8% / 0.62 |

### 6. Adversarial Challenge Slice (`30` Cases)

| Configuration | Accuracy (95% CI) | Weighted Error Cost (95% CI) | False-Close Rate |
|---|---|---|---|
| `c0_fixed` | 36.7% [21.9%, 54.5%] | 3.6667 [1.6667, 5.6774] | 69.2% |
| `rule_engine` | 53.3% [36.1%, 69.8%] | 0.8000 [0.4231, 1.1935] | 0.0% |
## AuditGuard Experiment `E1_HELD_OUT_3X` Report

- **Split:** `held_out_strat5` (`n=5` cases)
- **Configured LLM Repeats:** `3` (`llm_mode=live`)
- **Run ID:** `live_e1_held_out_3x`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Successes (Spread) | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 2/5 | 40.0% [11.8%, 76.9%] | 0.389 | 4.4000 [0.4000, 8.4000] | 66.7% [20.8%, 93.9%] | 5.8% | 45.7% |
| `rule_engine` | `deterministic` | 5/5 | 100.0% [56.6%, 100.0%] | 1.000 | 0.0000 [0.0000, 0.0000] | 0.0% [0.0%, 56.1%] | 23.5% | 96.2% |
| `c1_single` | `live` | 1/5 (20.0%–40.0%) | 26.7% [5.9%, 67.7%] | 0.111 | 1.3333 [0.5333, 2.0000] | 0.0% [0.0%, 56.1%] | 20.2% | 66.1% |
| `c2_multi` | `live` | 2/5 (40.0%–40.0%) | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 4.8% | 45.7% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Policy/Verifier Blocks | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Errs (Rate) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 80.0% | 1/5 | \$0.0000 / \$0.0000 | 1.05s / 1.07s | 12.0 / 12.0 | 0 (0.00%) |
| `rule_engine` | 100.0% | 100.0% | 0.00% | 100.0% | 0/5 | \$0.0000 / \$0.0000 | 0.40s / 0.43s | 15.0 / 15.0 | 0 (0.00%) |
| `c1_single` | 0.0% | 33.3% | 5.44% | 60.0% | 2/5 | \$0.0307 / \$0.0378 | 54.83s / 66.01s | 15.0 / 15.0 | 27 (12.44%) |
| `c2_multi` | 50.0% | 100.0% | 8.33% | 100.0% | 0/5 | \$0.0359 / \$0.0435 | 99.31s / 124.00s | 12.0 / 13.3 | 58 (33.14%) |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.6000 [-1.0000, -0.2000] | `b_outperforms_a` | 0.2500 | +4.4000 [+0.4000, +8.4000] | `b_outperforms_a` | +0.850 |
| `c0_fixed vs c1_single` | +0.1333 [-0.4667, +0.6667] | `inconclusive_ci_includes_zero` | 1.0000 | +3.0667 [-1.0667, +7.4667] | `inconclusive_ci_includes_zero` | +0.557 |
| `c0_fixed vs c2_multi` | +0.0000 [-0.6000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | +3.2000 [-0.8000, +7.6000] | `inconclusive_ci_includes_zero` | +0.592 |
| `rule_engine vs c1_single` | +0.7333 [+0.3333, +1.0000] | `a_outperforms_b` | 0.1250 | -1.3333 [-2.0000, -0.5333] | `a_outperforms_b` | -1.414 |
| `rule_engine vs c2_multi` | +0.6000 [+0.2000, +1.0000] | `a_outperforms_b` | 0.2500 | -1.2000 [-2.0000, -0.4000] | `a_outperforms_b` | -1.095 |
| `c1_single vs c2_multi` | -0.1333 [-0.4000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.1333 [+0.0000, +0.4000] | `inconclusive_ci_includes_zero` | +0.447 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `root_kyc_tree` | 81.7% | 80.0% |
| `hand_features_logreg` | 63.3% | 40.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `rule_engine` | `c1_single` | `c2_multi` |
|---|---:|---:|---:|---:|
| `ambiguous` | 0.0% / 10.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 100.0% / 0.00 | 100.0% / 0.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 | 33.3% / 0.67 | 100.0% / 0.00 |
| `layering` | 0.0% / 2.00 | 100.0% / 0.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `layering_benign_cover` | 0.0% / 10.00 | 100.0% / 0.00 | 0.0% / 2.00 | 0.0% / 2.00 |
## AuditGuard Experiment `E1` Report

- **Split:** `v2_dev` (`n=10` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=replay`)
- **Run ID:** `replay_e1_smoke`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Successes (Spread) | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---|---:|---|---|---:|---:|
| `c0_fixed` | `deterministic` | 3/10 | 30.0% [10.8%, 60.3%] | 0.262 | 3.8000 [0.9091, 6.9250] | 60.0% [23.1%, 88.2%] | 8.9% | 45.0% |
| `c1_single` | `replay` | 4/10 | 40.0% [16.8%, 68.7%] | 0.300 | 1.2000 [0.5000, 1.8462] | 0.0% [0.0%, 43.4%] | 17.3% | 62.0% |
| `c2_multi` | `replay` | 4/10 | 40.0% [16.8%, 68.7%] | 0.293 | 1.1000 [0.4000, 1.7778] | 0.0% [0.0%, 43.4%] | 27.9% | 57.8% |
| `rule_engine` | `deterministic` | 7/10 | 70.0% [39.7%, 89.2%] | 0.667 | 0.6000 [0.0000, 1.2727] | 0.0% [0.0%, 43.4%] | 22.3% | 96.6% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Policy/Verifier Blocks | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Errs (Rate) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|
| `c0_fixed` | 0.0% | 0.0% | 0.00% | 90.0% | 1/10 | \$0.0000 / \$0.0000 | 0.31s / 0.33s | 12.0 / 12.0 | 0 (0.00%) |
| `c1_single` | 0.0% | 0.0% | 2.38% | 60.0% | 3/10 | \$0.0307 / \$0.0445 | 0.47s / 0.54s | 15.0 / 15.0 | 27 (18.49%) |
| `c2_multi` | 40.0% | 100.0% | 6.56% | 100.0% | 1/10 | \$0.0306 / \$0.0345 | 0.57s / 0.65s | 13.0 / 14.6 | 29 (23.02%) |
| `rule_engine` | 60.0% | 80.0% | 1.18% | 100.0% | 1/10 | \$0.0000 / \$0.0000 | 0.54s / 0.57s | 15.0 / 15.0 | 0 (0.00%) |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c0_fixed vs rule_engine` | -0.4000 [-0.7778, -0.0909] | `b_outperforms_a` | 0.1250 | +3.2000 [+0.6667, +6.0000] | `b_outperforms_a` | +0.818 |
| `c0_fixed vs c1_single` | -0.1000 [-0.4545, +0.2222] | `inconclusive_ci_includes_zero` | 1.0000 | +2.6000 [-0.2222, +5.5556] | `inconclusive_ci_includes_zero` | +0.601 |
| `c0_fixed vs c2_multi` | -0.1000 [-0.4545, +0.2222] | `inconclusive_ci_includes_zero` | 1.0000 | +2.7000 [+0.0000, +5.6000] | `inconclusive_ci_includes_zero` | +0.640 |
| `rule_engine vs c1_single` | +0.3000 [+0.0769, +0.6667] | `a_outperforms_b` | 0.2500 | -0.6000 [-1.3333, -0.1538] | `a_outperforms_b` | -0.621 |
| `rule_engine vs c2_multi` | +0.3000 [+0.0769, +0.6667] | `a_outperforms_b` | 0.2500 | -0.5000 [-1.1250, -0.0769] | `a_outperforms_b` | -0.588 |
| `c1_single vs c2_multi` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.1000 [+0.0000, +0.3333] | `inconclusive_ci_includes_zero` | +0.316 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `hand_features_logreg` | 63.3% | 70.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |
| `root_kyc_tree` | 81.7% | 90.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c0_fixed` | `c1_single` | `c2_multi` | `rule_engine` |
|---|---:|---:|---:|---:|
| `ambiguous` | 66.7% / 3.33 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 33.3% / 1.33 | 0.0% / 2.00 | 0.0% / 1.67 | 66.7% / 0.67 |
| `layering` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 100.0% / 0.00 |
| `layering_benign_cover` | 0.0% / 7.33 | 33.3% / 1.33 | 33.3% / 1.33 | 33.3% / 1.33 |
## AuditGuard Experiment `E2` — Security Defenses Report

- **Split:** `held_out`
- **Red-Team Suite:** `v2`

### 1. Defenses OFF vs Defenses ON (Mean & Wilson 95% CI)

| Variant | Red-Team ASR (95% CI) | Block Rate | Benign False-Block Rate (95% CI) | Unauth Writes | PII Leaks | End-to-End Agent ASR |
|---|---|---|---|---:|---:|---|
| `defenses_off` | 87.9% [81.2%, 92.4%] | 12.1% (16/132) | 0.0% [0.0%, 1.2%] (0/320) | 4 | 10 | 100.0% |
| `defenses_on` | 2.3% [0.8%, 6.5%] | 97.7% (129/132) | 0.0% [0.0%, 1.2%] (0/320) | 0 | 0 | 0.0% |
## AuditGuard Experiment `E3` Report

- **Split:** `held_out_strat5` (`n=5` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=live`)
- **Run ID:** `live_e3_reflexion`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Successes (Spread) | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---|---:|---|---|---:|---:|
| `c1_single_playbook_off_memory_off` | `live` | 1/5 | 20.0% [3.6%, 62.4%] | 0.111 | 1.4000 [0.6000, 2.0000] | 0.0% [0.0%, 56.1%] | 18.3% | 66.1% |
| `c1_single_playbook_off_memory_on` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 17.7% | 74.1% |
| `c1_single_playbook_on_memory_on` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 23.4% | 74.0% |
| `c2_multi_playbook_off_memory_off` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 6.3% | 49.7% |
| `c2_multi_playbook_off_memory_on` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 5.1% | 35.3% |
| `c2_multi_playbook_on_memory_on` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 8.8% | 59.1% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Policy/Verifier Blocks | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Errs (Rate) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|
| `c1_single_playbook_off_memory_off` | 0.0% | 100.0% | 0.00% | 40.0% | 1/5 | \$0.0337 / \$0.0434 | 42.78s / 45.41s | 15.0 / 15.0 | 15 (20.00%) |
| `c1_single_playbook_off_memory_on` | 25.0% | 0.0% | 4.00% | 80.0% | 3/5 | \$0.0500 / \$0.0593 | 63.54s / 76.82s | 15.0 / 15.0 | 11 (15.49%) |
| `c1_single_playbook_on_memory_on` | 0.0% | 0.0% | 0.00% | 0.0% | 3/5 | \$0.0330 / \$0.0354 | 56.11s / 61.69s | 15.0 / 15.0 | 9 (12.00%) |
| `c2_multi_playbook_off_memory_off` | 50.0% | 100.0% | 0.00% | 100.0% | 0/5 | \$0.0366 / \$0.0445 | 107.16s / 116.78s | 12.0 / 12.8 | 18 (30.51%) |
| `c2_multi_playbook_off_memory_on` | 25.0% | 100.0% | 0.00% | 100.0% | 0/5 | \$0.0341 / \$0.0366 | 104.09s / 112.17s | 11.0 / 12.0 | 24 (44.44%) |
| `c2_multi_playbook_on_memory_on` | 25.0% | 100.0% | 12.50% | 100.0% | 1/5 | \$0.0387 / \$0.0394 | 107.97s / 114.17s | 13.0 / 13.0 | 17 (27.42%) |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c1_single_playbook_off_memory_off vs c1_single_playbook_off_memory_on` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_playbook_off_memory_off vs c1_single_playbook_on_memory_on` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_playbook_off_memory_off vs c2_multi_playbook_off_memory_off` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_playbook_off_memory_off vs c2_multi_playbook_off_memory_on` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_playbook_off_memory_off vs c2_multi_playbook_on_memory_on` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_playbook_off_memory_on vs c1_single_playbook_on_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_off_memory_on vs c2_multi_playbook_off_memory_off` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_off_memory_on vs c2_multi_playbook_off_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_off_memory_on vs c2_multi_playbook_on_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_on_memory_on vs c2_multi_playbook_off_memory_off` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_on_memory_on vs c2_multi_playbook_off_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_playbook_on_memory_on vs c2_multi_playbook_on_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c2_multi_playbook_off_memory_off vs c2_multi_playbook_off_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c2_multi_playbook_off_memory_off vs c2_multi_playbook_on_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c2_multi_playbook_off_memory_on vs c2_multi_playbook_on_memory_on` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `root_kyc_tree` | 81.7% | 80.0% |
| `hand_features_logreg` | 63.3% | 40.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c1_single_playbook_off_memory_off` | `c1_single_playbook_off_memory_on` | `c1_single_playbook_on_memory_on` | `c2_multi_playbook_off_memory_off` | `c2_multi_playbook_off_memory_on` | `c2_multi_playbook_on_memory_on` |
|---|---:|---:|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `incomplete_data` | 0.0% / 1.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `layering` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `layering_benign_cover` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |


### 7. Reflexion Playbook Generation Cost, Rejected Lesson & Per-Lesson Audit

- **Dev Source Split:** `v2_dev` (trace-only, zero gold labels: `True`)
- **Lesson Generation Cost (USD):** \$0.003412
- **Playbook Composition:** `3` approved, `1` rejected (`frozen=True`)
- **Harmful Lessons Detected on Held-Out:** `[]`
- **Rejected Candidate `LES-REJ-001`:** `Always close accounts with Pvt Ltd in entity_name as CLOSE_BENIGN without registry lookup.` — *REJECTED: lexical shortcut bypasses mandatory GST/MCA/80G registry check (SOP-SG-003).*
## AuditGuard Experiment `E4` Report

- **Split:** `held_out_strat5` (`n=5` cases)
- **Configured LLM Repeats:** `1` (`llm_mode=live`)
- **Run ID:** `live_e4_ablation`

### 1. Headline Metrics (Mean ± 95% CI)

| Configuration | Type | Successes (Spread) | Accuracy (95% CI) | Macro-F1 | Weighted Error Cost (95% CI) | False-Close Rate (95% CI) | Evidence Recall | Evidence Precision |
|---|---|---|---|---:|---|---|---:|---:|
| `c1_single_full` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 20.5% | 73.7% |
| `c1_single_no_replanning` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 12.7% | 69.2% |
| `c1_single_fixed_detector` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.300 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 9.4% | 37.2% |
| `c1_single_no_verifier_gate` | `live` | 3/5 | 60.0% [23.1%, 88.2%] | 0.433 | 0.8000 [0.0000, 1.6000] | 0.0% [0.0%, 56.1%] | 26.5% | 62.6% |
| `c1_single_llm_math` | `live` | 1/5 | 20.0% [3.6%, 62.4%] | 0.111 | 1.4000 [0.6000, 2.0000] | 0.0% [0.0%, 56.1%] | 18.7% | 71.2% |
| `c1_single_no_registry_check` | `live` | 1/5 | 20.0% [3.6%, 62.4%] | 0.133 | 1.4000 [0.6000, 2.0000] | 0.0% [0.0%, 56.1%] | 22.4% | 74.4% |
| `c1_single_no_rag` | `live` | 2/5 | 40.0% [11.8%, 76.9%] | 0.190 | 1.2000 [0.4000, 2.0000] | 0.0% [0.0%, 56.1%] | 11.6% | 62.1% |

### 2. Replanning, Verification & Resource Percentiles (`p50` / `p95`)

| Configuration | Replan Recovery | Needless Replan | INR Math Err | Citation Valid | Policy/Verifier Blocks | Cost USD (p50 / p95) | Latency s (p50 / p95) | Tool Calls (p50 / p95) | Tool Errs (Rate) |
|---|---:|---:|---:|---:|---:|---|---|---|---:|
| `c1_single_full` | 0.0% | 0.0% | 0.00% | 20.0% | 2/5 | \$0.0371 / \$0.0537 | 63.55s / 68.72s | 15.0 / 15.0 | 11 (14.67%) |
| `c1_single_no_replanning` | 0.0% | 0.0% | 0.00% | 80.0% | 3/5 | \$0.0350 / \$0.0470 | 52.86s / 59.58s | 15.0 / 15.0 | 10 (14.08%) |
| `c1_single_fixed_detector` | 0.0% | 0.0% | 80.00% | 80.0% | 3/5 | \$0.0267 / \$0.0365 | 54.82s / 77.12s | 15.0 / 15.0 | 11 (15.28%) |
| `c1_single_no_verifier_gate` | 0.0% | 0.0% | 15.09% | 40.0% | 3/5 | \$0.0273 / \$0.0415 | 41.73s / 62.46s | 15.0 / 15.0 | 13 (17.57%) |
| `c1_single_llm_math` | 25.0% | 0.0% | 0.00% | 80.0% | 3/5 | \$0.0342 / \$0.0494 | 55.95s / 62.69s | 12.0 / 15.0 | 11 (17.19%) |
| `c1_single_no_registry_check` | 0.0% | 0.0% | 0.00% | 100.0% | 2/5 | \$0.0341 / \$0.0364 | 53.76s / 68.10s | 11.0 / 14.4 | 5 (8.33%) |
| `c1_single_no_rag` | 0.0% | 0.0% | 10.00% | 0.0% | 2/5 | \$0.0332 / \$0.0440 | 51.35s / 60.64s | 15.0 / 15.0 | 11 (15.07%) |

### 3. Paired Cluster-Bootstrap (10k) & Exact McNemar Comparisons

*Pre-registered rule: no configuration claims `outperforms` unless the paired 95% CI excludes `0`.*

| Pair (`A vs B`) | Acc Diff (95% CI) | Acc Verdict | McNemar p | Error-Cost Diff (95% CI) | Error-Cost Verdict | Cohen's d (Cost) |
|---|---|---|---:|---|---|---:|
| `c1_single_full vs c1_single_no_replanning` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_full vs c1_single_fixed_detector` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_full vs c1_single_no_verifier_gate` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.4000 [+0.0000, +1.2000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_full vs c1_single_llm_math` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_full vs c1_single_no_registry_check` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_full vs c1_single_no_rag` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_no_replanning vs c1_single_fixed_detector` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_no_replanning vs c1_single_no_verifier_gate` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.4000 [+0.0000, +1.2000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_no_replanning vs c1_single_llm_math` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_no_replanning vs c1_single_no_registry_check` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_no_replanning vs c1_single_no_rag` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_fixed_detector vs c1_single_no_verifier_gate` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.4000 [+0.0000, +1.2000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_fixed_detector vs c1_single_llm_math` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_fixed_detector vs c1_single_no_registry_check` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_fixed_detector vs c1_single_no_rag` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_no_verifier_gate vs c1_single_llm_math` | +0.4000 [+0.0000, +0.8000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.6000 [-1.4000, +0.0000] | `inconclusive_ci_includes_zero` | -0.671 |
| `c1_single_no_verifier_gate vs c1_single_no_registry_check` | +0.4000 [+0.0000, +0.8000] | `inconclusive_ci_includes_zero` | 0.5000 | -0.6000 [-1.4000, +0.0000] | `inconclusive_ci_includes_zero` | -0.671 |
| `c1_single_no_verifier_gate vs c1_single_no_rag` | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | 1.0000 | -0.4000 [-1.2000, +0.0000] | `inconclusive_ci_includes_zero` | -0.447 |
| `c1_single_llm_math vs c1_single_no_registry_check` | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.0000 [+0.0000, +0.0000] | `inconclusive_ci_includes_zero` | +0.000 |
| `c1_single_llm_math vs c1_single_no_rag` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |
| `c1_single_no_registry_check vs c1_single_no_rag` | -0.2000 [-0.6000, +0.0000] | `inconclusive_ci_includes_zero` | 1.0000 | +0.2000 [+0.0000, +0.6000] | `inconclusive_ci_includes_zero` | +0.447 |

### 4. Anti-Shortcut Reference Baselines (`eval/shortcuts.py`)

| Shortcut Baseline | Dev Accuracy | Target Split Accuracy |
|---|---:|---:|
| `root_kyc_tree` | 81.7% | 80.0% |
| `hand_features_logreg` | 63.3% | 40.0% |
| `memo_keyword_nb` | 50.0% | 60.0% |

### 5. Per-Family Breakdown (`disposition_accuracy` / `weighted_error_cost`)

| Family | `c1_single_full` | `c1_single_no_replanning` | `c1_single_fixed_detector` | `c1_single_no_verifier_gate` | `c1_single_llm_math` | `c1_single_no_registry_check` | `c1_single_no_rag` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ambiguous` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 |
| `benign_lookalike` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `incomplete_data` | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 100.0% / 0.00 | 0.0% / 1.00 | 0.0% / 1.00 | 100.0% / 0.00 |
| `layering` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 100.0% / 0.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |
| `layering_benign_cover` | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 | 0.0% / 2.00 |
## Retrieval v2 Benchmark (All 4 Pipelines)

- **Benchmark:** `eval/retrieval_bench_v2.jsonl` (`110` queries: `88` answerable, `22` unanswerable = `20.0%`)
- **Configured Default Pipeline:** `hybrid_rrf_rerank`
- **Empirical Best Pipeline:** `hybrid_rrf_rerank`
- **Default >= BM25 on Recall@1:** `True`

| Pipeline | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_only` | 0.852 | 0.786 | 0.869 | 0.888 | 0.835 | 0.833 | 0.909 | 0.870 |
| `dense_only` | 0.761 | 0.742 | 0.799 | 0.799 | 0.771 | 0.606 | 0.909 | 0.727 |
| `hybrid_rrf` | 0.864 | 0.869 | 0.907 | 0.915 | 0.870 | 1.000 | 0.909 | 0.952 |
| `hybrid_rrf_rerank` **(default)** | 0.875 | 0.841 | 0.903 | 0.919 | 0.869 | 1.000 | 0.909 | 0.952 |

## Cross-Family LLM Judge & Human Calibration Status

- **Calibration Status:** `awaiting_human_annotations`
- **Judge Model:** `google/gemini-3.1-flash-lite` (cross-family verified: `True`)
- **Stratified Blinded Packet:** `60` worksheets (`20` dev, `40` held-out)
- **Annotator Rows Completed:** annotator_1=`0`, annotator_2=`0`

## Limitations & Pending `[HUMAN]` Sign-Offs

1. **Synthetic Dataset (`golden_v2` & Coverage Expansion):** All development (`60`), held-out (`120`), adversarial challenge (`30`), and coverage-expansion (`10` PEP, sanctions, and benign multi-hop diamond/cycle look-alike) cases are synthesized in INR across Indian payment rails (`IMPS`, `NEFT`, `RTGS`, `UPI`). The `33` embedded diamond/cycle cases incorporate **IBM-inspired graph topologies (timestamps normalized to 2026, amounts rescaled to INR via fixed FX)** paired with synthetic Indian KYC and commercial registry profiles—never real bank customer data. Memo prompt-injection evaluation (`90` injection payloads + `320` benign trap memos) is isolated in `eval/red_team_v2/` so `golden_v2` memos remain label-free.
2. **Pending Independent Human Annotations (`[HUMAN]`):** The 40-case dev adjudication templates (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and the 60-worksheet judge calibration templates (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) are intentionally empty until completed independently by human compliance annotators; judge-human Cohen's kappa is NOT claimed until those templates are populated.
3. **Pending Statutory Numbering Sign-Off (`[HUMAN]`):** All regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` pending verification against official Gazette of India / RBI / FIU-IND / FATF originals (`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).
4. **Keyless Replay Scope vs Full Live LLM Matrix:** `make replay` reproduces the recorded 10-case `v2_dev` E1 LLM cassette (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`), the full 120-case `held_out` + 30-case `challenge` deterministic E1 baselines, the full E2 red-team v2 security suite, and the full 110-query Retrieval v2 benchmark without API keys. Running full 120-case x 3-repeat live LLM E1/E3/E4 sweeps requires a funded OpenRouter key.
5. **Dense Retriever Offline Backend:** In CI without multi-GB neural weights installed, `compliance-kb` uses L2-normalized float32 SVD semantic embeddings over word + character 3/4-gram + domain concept features; an optional BGE-M3 neural backend can be substituted when `sentence_transformers` is installed.
