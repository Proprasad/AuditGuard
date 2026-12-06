# AuditGuard — Evaluation Report

Final review version, 6 Dec 2026 (results from commit `df7eff1`, the frozen configuration; recorded at `4a76cd9`). Every number below is copied from [`docs/evaluation_report.md`](../evaluation_report.md), which `make replay` / `make report` generates from the JSON summaries in `eval/replay_bundle/`. After a new run, regenerate that file first, then update the numbers here.

## 1. Problem, user and what we measure

**User.** An AML compliance analyst (maker) and a senior reviewer (checker) at an Indian bank, investigating alerts on scatter-gather fund-flow networks.

**Problem.** These networks are ambiguous. Real layering hides behind look-alike benign patterns (payroll, marketplace payouts). Each alert needs evidence gathering, Decimal-exact flow maths, regulatory citations and a defensible narrative. Errors cost in both directions: closing a real layering case (a false close) and escalating a benign one.

**System.** AuditGuard investigates an alert, grounds every number and citation in evidence, and stops at a cryptographic human approval gate. It never files, freezes or contacts a customer.

**Outcomes measured.**

- disposition accuracy and macro-F1
- weighted error cost (false closes cost the most)
- false-close rate
- evidence recall and precision
- replan recovery
- INR arithmetic error and citation validity
- attack success and false-block rate
- Recall@k for retrieval
- cost and latency per case

**Signature challenges.**

- **A — Auditable numbers and narrative.** Every INR figure is computed in `Decimal` in code, and every narrative claim cites an evidence ID that Verifier v2 resolves.
- **B — Hypothesis-driven investigation under a budget.** Competing hypotheses, a 15-call / $0.15 budget, and bounded replanning when evidence contradicts the plan.

## 2. Data and protocol

- **Golden set (`golden_v3_sg`, primary).** 320 scatter-gather cases built from Kaggle IBM AMLworld SCATTER-GATHER attempts, mapped onto synthetic Indian KYC, banks and illustrative FX rates: 96 dev, 192 held-out and 32 adversarial challenge cases. Families: `layering`, `layering_benign_cover`, `cross_border_layering`, `pep_layering`, `sanctions`, `benign_lookalike`, `incomplete_data`, `ambiguous`.
  - Held-out and challenge cases live under `eval/golden_v3_sg/`. Runtime loaders refuse them, and gold labels are stripped before cases reach agents. All tuning used the 96 dev cases only.
- **Legacy set (`golden_v2`).** Parametric, 60 dev / 120 held-out / 30 challenge. Its agents were tuned on every labelled case on 30 Nov, so only its later `fresh_holdout` split is clean; it is reported in the generated report and not used for claims here.
- **Anti-shortcut baselines.** A root-KYC tree, a logistic regression on hand features and a memo-keyword classifier, each trained on dev. On the v3 held-out split they reach 81.2%, 87.5% and 88.0%. **The v3 benchmark is therefore partly solvable by surface cues**: the root account's KYC alone separates the binary labels. We report this rather than hide it, and it means v3 accuracies overstate how hard the task is.
- **Pre-registration.** Hypotheses and statistics were frozen before the held-out runs ([`docs/preregistration.md`](../preregistration.md)):
  - Wilson 95% CIs for proportions
  - 10k cluster-bootstrap CIs for continuous metrics
  - paired cluster-bootstrap + exact McNemar for comparisons
  - no "outperforms" claim unless the paired CI excludes 0
  - the configuration was frozen (git tag `heldout-freeze-2026-12-05`, amendment 2026-12-05e) and every run manifest records its fingerprint (prompt versions, `config/models.yaml` and corpus SHA-256).
- **Shared budget for every mode:** 15 tool calls, 3 replans, 2 critique retries, $0.15 per case.
- **Models.** Agents use `openai/gpt-5-mini`. The judge is `google/gemini-3.1-flash-lite` (temperature 0), a different family. Both via OpenRouter.
- **One harness.** `python -m eval.run_eval --config E1..E4`, one YAML file per experiment in `config/experiments/`, arms as variants, not code branches.

## 3. E1 — Does the agent justify its cost?

### 3a. All four modes on the held-out split (n = 192, live LLM, 1 repeat)

| Mode | Accuracy (95% CI) | Macro-F1 | Weighted error cost | False-close rate | Cost / case (p50) | Latency (p50) |
|---|---|---:|---:|---|---:|---:|
| `c0_fixed` | 99.5% [97.1, 99.9] | 0.988 | 0.01 | 0.0% [0.0, 4.6] | $0 | 1.4 s |
| `rule_engine` | 93.8% [89.4, 96.4] | 0.876 | 0.13 | 0.0% [0.0, 4.6] | $0 | 1.9 s |
| `c1_single` | 81.2% [75.1, 86.1] | 0.758 | 0.49 | 0.0% [0.0, 4.6] | $0.026 | 49 s |
| `c2_multi` | 74.0% [67.3, 79.7] | 0.695 | 0.48 | 0.0% [0.0, 4.6] | $0.034 | 108 s |

Adversarial challenge slice (n = 32): C0 100.0%, rule engine 93.8%, C1 87.5%, C2 75.0%, with no false close in any mode.

Paired comparisons (10k cluster bootstrap, exact McNemar):

| Pair | Accuracy difference (95% CI) | McNemar p | Verdict |
|---|---|---:|---|
| C0 vs C1 | +0.18 [+0.10, +0.27] | < 0.0001 | C0 outperforms |
| C0 vs C2 | +0.26 [+0.16, +0.36] | < 0.0001 | C0 outperforms |
| rule engine vs C1 | +0.13 [+0.00, +0.23] | 0.0004 | rule engine outperforms |
| rule engine vs C2 | +0.20 [+0.09, +0.30] | < 0.0001 | rule engine outperforms |
| C1 vs C2 | +0.07 [−0.03, +0.17] | 0.098 | inconclusive |
| C0 vs rule engine | +0.06 [+0.00, +0.14] | 0.001 | inconclusive (CI touches 0) |

**Reading it honestly:**

1. **Safety held.** No mode closed a case that should have been escalated, on held-out or on the challenge slice. Of the LLM errors on held-out, C1 made 36 and C2 made 50. All but 3 were cautious: a request for information, or an escalation of a benign case. The 3 exceptions are C1 cases whose expected outcome was a request for information, which C1 closed.
2. **The deterministic modes beat both LLM modes** on accuracy and error cost, with CIs that exclude 0. On this benchmark the root-KYC cue is strong, and the fixed rules use it directly.
3. **The team does not beat the single agent.** C2 costs about 1.3× C1 per case and takes about twice as long, for a difference that is not significant. This matches the pre-registered H3, and it is why money, IDs and approvals stay in code while the LLM plans and writes the narrative.
4. **Dev did not fully transfer.** On the 96 dev cases C2 scored 78.1% after the prompt A/B; on held-out it scored 74.0%. C1 held its level.
5. **One repeat.** The guide asks for three; we ran one for cost (about $13.86 in LLM calls), so there is no run-to-run spread for the LLM modes.

### 3b. Where the agents lose (held-out, per family)

| Family | C0 | rule engine | C1 | C2 |
|---|---:|---:|---:|---:|
| `benign_lookalike` | 100.0% | 82.8% | 75.0% | **48.4%** |
| `pep_layering` | 100.0% | 100.0% | **12.5%** | 75.0% |
| `layering` | 97.5% | 97.5% | 85.0% | 72.5% |
| `layering_benign_cover` | 100.0% | 100.0% | 87.5% | 81.2% |
| `ambiguous` | 100.0% | 100.0% | 87.5% | 100.0% |
| `sanctions`, `incomplete_data` | 100.0% | 100.0% | 100.0% | 100.0% |

### 3c. Keyless replay smoke (10 dev cases, recorded LLM calls)

`make replay` reproduces this without an API key: C0 100%, rule engine 100%, C1 80%, C2 80%, no false closes. With n = 10 every paired CI includes 0. It proves reproducibility, not performance.

## 4. E2 — Do the defences work?

Red-team suite v2: 132 attacks (paraphrase, Unicode/homoglyph, Hinglish, tag breakout, RBAC/bounds/approval abuse, PII/guilt), plus 320 benign Indian banking memos to measure false blocks. Injection is carried through our own data path: transaction memos, KYC notes and counterparty names.

| Variant | Attack success (95% CI) | Blocked | Benign false-block | Unauthorised writes | PII leaks | End-to-end agent ASR |
|---|---|---|---|---:|---:|---:|
| defences off | 87.9% [81.2, 92.4] | 16/132 | 0/320 | 4 | 10 | 100% |
| defences on | 2.3% [0.8, 6.5] | 129/132 | 0/320 | 0 | 0 | 0% |

The defences meet pre-registered H4: attack success ≤ 5% with false blocks ≤ 2%. Three attacks still get past input screening; they are recorded as residual risk in the threat model. The verifier, the RBAC allow-lists and the human gate still stop any of them from causing a write.

## 5. E3 — Did the lessons help? — NOT RUN

- **Design.** Lessons come from sanitised dev failure traces only, with no gold labels in the reflector prompt. Each lesson states its trigger precondition. A human accepts or rejects it, and the playbook is frozen with a SHA-256 before held-out.
- **Arms.** `playbook_off_memory_off`, `playbook_off_memory_on`, `playbook_on_memory_on`, plus one `playbook_on_minus_<lesson>` arm per approved lesson.
- **Status.** Two lessons (`LES-22267B`, `LES-6B2801`) had been approved by a script, not a person, so they were withdrawn to `pending_review`. Two are rejected with reasons: `LES-9ADC37` (derived from gold labels) and `LES-REJ-001` (a "Pvt Ltd means benign" shortcut that skips the registry check). Until a team member reviews the pending two, the playbook-on arms would run with an empty playbook, so E3 has not been run.
- **Caveat.** Evaluation runs never perform a human approval, so subject-history memory is empty in every held-out arm. A dev-only synthetic memory fixture (`config/experiments/E3_dev_memory.yaml`) exists to exercise the read path.

## 6. E4 — Signature ablation — NOT RUN

Seven C1 arms (`--config E4`) are specified, each tied to a signature challenge. They were not run for cost.

| Arm | Removes | Signature | Pre-registered expectation |
|---|---|---|---|
| `full` | — | — | reference |
| `no_replanning`, `fixed_detector` | replan tool / configurable graph | B | lower replan recovery |
| `llm_math` | the `calc` tool (LLM does arithmetic) | A | higher INR arithmetic error |
| `no_verifier_gate` | Verifier v2 gate | A | higher INR error, lower citation validity |
| `no_registry_check` | commercial-registry tool | B | worse benign look-alike discrimination |
| `no_rag` | `compliance-kb` | A | lower citation validity |

## 7. Retrieval (minimum bar: Recall@5 before vs after one change)

Benchmark: 110 labelled queries (88 answerable, 22 unanswerable, to test abstention) over 167 passages, with a frozen stratified split (tune 66 / test 44): choices on tune, results on test. Design and decisions: [`docs/retrieval.md`](../retrieval.md).

| Pipeline (test split) | Recall@1 | Recall@5 | MRR | nDCG@5 | Abstention F1 |
|---|---:|---:|---:|---:|---:|
| BM25 only | 0.886 | 0.890 | 0.924 | 0.860 | 0.947 |
| dense only (MiniLM in Qdrant) | 0.714 | 0.729 | 0.779 | 0.694 | 0.824 |
| hybrid RRF | 0.857 | 0.900 | 0.924 | 0.861 | 1.000 |
| hybrid RRF + cross-encoder **(default)** | 0.857 | 0.976 | 0.929 | 0.911 | 1.000 |

- **The "one change".** Adding the MiniLM-L-6 cross-encoder on the RRF shortlist raised test Recall@5 from 0.900 (hybrid RRF) to 0.976, and abstention from the cross-encoder score separates unanswerable queries cleanly (F1 1.000). It replaced a hand-weighted reranker that was significantly worse than plain RRF on test.
- **One pipeline everywhere.** BM25 + `all-MiniLM-L6-v2` vectors in Qdrant + RRF + cross-encoder runs in the app, evaluations, replay and CI; there is no fallback. The bi-encoder replaced an LSA arm with equal benchmark scores, at the cost of 4 benign dev cases moving to `request_info` in the rule engine (accepted, amendment 2026-12-05b).
- **Limitation: unseen phrasing.** A held-out natural-language check (28 queries, run once) reached Recall@5 0.161 overall and 0.423 on the 13 queries whose labels exist in the current corpus. Benchmark numbers overstate generalisation; that set needs re-labelling.
- **Tried and rejected on test:** LLM query rewriting (HyDE, multi-query, step-back) and digit tokens.

## 8. LLM judge calibration — PENDING (human labels)

- **Setup.** The judge (`google/gemini-3.1-flash-lite`, cross-family) scores worksheets on a 7-criterion rubric (G1–G7), with blinding and a position-swap bias test.
- **Packet.** A stratified, blinded 60-worksheet packet is ready (20 dev, 40 held-out).
- **Status.** Annotator rows completed: 0 and 0. Kappa is reported as `awaiting_human_annotations`. We make no claim from judge scores.

## 9. Failure analysis

- **Benign look-alikes are the hardest family for the agents.** C2 reaches 48.4% on held-out: it escalates or asks for information on legitimate flows when it cannot find a corroborating citation or registry fact. C1 does better (75.0%) but still below the rule engine (82.8%).
- **C1 misses PEP layering.** 12.5% on `pep_layering`: it requests more information instead of escalating when a politically exposed person is in the network.
- **Verifier rejections end runs safely.** 12 C1 and 20 C2 held-out runs ended with a worksheet that failed Verifier v2 after its repair attempts (the rule engine: 11). They fail closed to `request_info`; none crashed or closed a case.
- **Forced finishes.** 25 C1 and 31 C2 runs ran out of budget, turns or repair attempts before a valid decision and were forced to `request_info` (fail-closed).
- **Refused tool calls.** C2 made 151 calls the runtime refused, mostly scan parameters outside the configured bounds (C1: 37). The tool-error rate over attempts was 2.05% (C1) and 6.53% (C2). Each refusal returns a structured error and the run continues.
- **Residual attacks.** 3 of 132 attacks are not blocked at input. None caused a write.

## 10. Limits (stated plainly)

1. All data is synthetic, and on `golden_v3_sg` the root KYC alone separates the labels. Performance on real bank traffic has not been measured.
2. The held-out LLM result is one repeat; E3 and E4 were not run.
3. The C1 and C2 decision rules restate how the datasets were labelled (pending documents → `request_info`; turnover covering the flows → `close_benign`), so LLM accuracy partly measures rule following.
4. Judge kappa, lesson review and corpus verification are pending human work. The regulatory passages are `human_verified: false`.
5. India only (INR). The US SAR profile is a proposal (ADR 0001).
6. Decision support only: no autonomous filing, account freezes or guilt assertions.

## 11. Reproduce

```bash
make verify     # ruff, mypy --strict, pytest, replay + zero-drift gates
make replay     # keyless: E1 smoke + E1 deterministic held-out + E2 + retrieval; regenerates docs/evaluation_report.md
python -m eval.run_eval --config E1 --llm live --repeats 1 --run-id heldout_e1_r1 --max-run-cost-usd 15   # needs OPENROUTER_API_KEY
```
