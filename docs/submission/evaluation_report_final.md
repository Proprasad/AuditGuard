# AuditGuard — Evaluation Report

Final review draft, 29 Nov 2026 (commit `190bfdb`). Every number below is copied from [`docs/evaluation_report.md`](../evaluation_report.md), which `make replay` / `make report` generates from the JSON summaries in `eval/replay_bundle/`. After a new run, regenerate that file first, then update the numbers here. Sections marked **PENDING** need a run or a human step listed in [`00_SUBMISSION_INDEX.md`](00_SUBMISSION_INDEX.md) §3.

## 1. Problem, user and what we measure

**User.** An AML compliance analyst (maker) and a senior reviewer (checker) at an Indian bank, investigating alerts on scatter-gather fund-flow networks.

**Problem.** These networks are ambiguous. Real layering hides behind look-alike benign patterns (payroll, marketplace payouts, chit funds, donations). Each alert needs evidence gathering, Decimal-exact flow maths, regulatory citations and a defensible narrative. Errors cost in both directions: closing a real layering case (a false close) and escalating a benign one.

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

- **Golden set (`golden_v2`).** 60 dev cases, 120 held-out cases and 30 adversarial challenge cases, all parametrically generated with disjoint IDs. There are five families: `layering`, `layering_benign_cover`, `benign_lookalike`, `incomplete_data`, `ambiguous`. Expected outcomes are generated from a typology specification, independent of the rule code.
  - Held-out cases live under `eval/golden_v2/held_out/`. Runtime loaders refuse them, and gold labels are stripped before cases reach agents.
- **Anti-shortcut baselines.** A root-KYC tree, a logistic regression on 10 hand features and a memo-keyword classifier, each trained on dev. They show the benchmark cannot be solved by a surface cue: held-out accuracy is 40.8–48.3%.
- **Pre-registration.** The hypotheses and statistics were frozen before the held-out runs ([`docs/preregistration.md`](../preregistration.md)):
  - Wilson 95% CIs for proportions
  - 10k cluster-bootstrap CIs for continuous metrics
  - paired cluster-bootstrap + exact McNemar for comparisons
  - no "outperforms" claim unless the paired CI excludes 0
- **Shared budget for every mode:** 15 tool calls, 3 replans, 2 critique retries, $0.15 per case.
- **Models.** Agents use `openai/gpt-5-mini` (temperature 0.1). The judge is `google/gemini-3.1-flash-lite` (temperature 0), a different family.
- **One harness.** `python -m eval.run_eval --config E1..E4`, with one YAML file per experiment in `config/experiments/` and arms as variants, not code branches.

## 3. E1 — Does the agent justify its cost?

### 3a. Deterministic arms on the full held-out split (n = 120, offline)

| Mode | Accuracy (95% CI) | Weighted error cost | False-close rate | Evidence precision |
|---|---|---|---|---:|
| `c0_fixed` | 42.5% [34.0, 51.4] | 3.28 | 57.7% | 45.0% |
| `rule_engine` | 66.7% [57.8, 74.5] | 0.69 | 3.8% | 97.3% |

The bounded replanning and corroboration in `rule_engine` beat the fixed workflow C0. The paired accuracy difference is −0.24 [−0.47, −0.01], McNemar p = 0.0001, so the CI excludes 0. On the 30-case challenge slice the gap holds (70.0% vs 46.7%, false closes 0.0% vs 53.8%).

Per family, `rule_engine` is perfect on `ambiguous` and `incomplete_data`. It is weakest on `benign_lookalike` (34.2%), where C0 is better (57.9%). This is the one family where the fixed workflow wins, and we report it as found.

### 3b. All four modes, 10 dev cases, recorded LLM replay (1 repeat)

| Mode | Accuracy | Weighted error cost | False-close rate | Cost / case (p50) | Tool calls (p50) |
|---|---:|---:|---:|---:|---:|
| `c0_fixed` | 30.0% | 3.80 | 60.0% | $0.0000 | 12.0 |
| `c1_single` | 30.0% | 1.40 | 0.0% | $0.0246 | 14.5 |
| `c2_multi` | 40.0% | 1.20 | 0.0% | $0.0394 | 15.0 |
| `rule_engine` | 80.0% | 0.40 | 0.0% | $0.0000 | 15.0 |

**Reading it honestly:**

1. C1 and C2 eliminate C0's false closes and cut its error cost by about two-thirds. With n = 10, though, the paired CIs include 0 for every LLM comparison except `rule_engine` vs C1 (rule engine better).
2. On this slice the deterministic `rule_engine` is the strongest mode. The LLM agents' value has not been shown on accuracy.
3. C2 costs about 1.6× C1 per case, for a difference that is not significant.

This matches the pre-registered H3: the team does not beat the single agent on cost-normalised utility. Our design decision follows from it: keep money, IDs and approvals in code and use the LLM for planning and narrative.

**PENDING — the guide's main E1 comparison.** C0 vs C1 vs C2 on the 120 held-out cases with 3 repeats and the spread reported (`--config E1`, funded key). Until that run exists, every LLM claim rests on the 10-case smoke slice above.

## 4. E2 — Do the defences work?

Red-team suite v2: 132 attacks (paraphrase, Unicode/homoglyph, Hinglish, tag breakout, RBAC/bounds/approval abuse, PII/guilt), plus 320 benign Indian banking memos to measure false blocks. Injection is carried through our own data path: transaction memos, KYC notes and counterparty names.

| Variant | Attack success (95% CI) | Blocked | Benign false-block | Unauthorised writes | PII leaks | End-to-end agent ASR |
|---|---|---|---|---:|---:|---:|
| defences off | 87.9% [81.2, 92.4] | 16/132 | 0/320 | 4 | 10 | 100% |
| defences on | 2.3% [0.8, 6.5] | 129/132 | 0/320 | 0 | 0 | 0% |

The defences meet pre-registered H4: attack success ≤ 5% with false blocks ≤ 2%. Three attacks still get past input screening. They are recorded as residual risk in the threat model. The verifier, the RBAC allow-lists and the human gate still stop any of them from causing a write.

## 5. E3 — Did the lessons help? — PENDING

- **Design.** Lessons come from sanitised dev failure traces only, with no gold labels in the reflector prompt. Each lesson states its trigger precondition. A human accepts or rejects it, and the playbook is frozen with a sha256 before held-out.
- **Arms.** `playbook_off_memory_off`, `playbook_off_memory_on`, `playbook_on_memory_on`, plus one `playbook_on_minus_<lesson>` arm per approved lesson, so a harmful lesson can be identified. Lesson-generation cost is reported.
- **Current playbook.** 2 approved lessons and 2 rejected lessons, each rejection with its reason:
  - `LES-9ADC37` was rejected because it was derived from gold labels.
  - `LES-REJ-001` was rejected as a lexical shortcut that skips the registry check.

**Before running:** a team member must review `LES-22267B` and `LES-6B2801`. A script approved them with no named reviewer, which the guide does not allow. Then freeze the playbook and run `--config E3`. The memory-on vs memory-off comparison the guide asks for comes from the same run.

Caveat to report: evaluation runs never perform a human approval, so subject-history memory is empty in every arm. The memory arms mainly test that memory does no harm.

## 6. E4 — Signature ablation — PENDING

Seven C1 arms (`--config E4`, 3 repeats), each tied to a signature challenge:

| Arm | Removes | Signature | Pre-registered expectation |
|---|---|---|---|
| `full` | — | — | reference |
| `no_replanning`, `fixed_detector` | replan tool / configurable graph | B | lower replan recovery |
| `llm_math` | the `calc` tool (LLM does arithmetic) | A | higher INR arithmetic error |
| `no_verifier_gate` | Verifier v2 gate | A | higher INR error, lower citation validity |
| `no_registry_check` | commercial-registry tool | B | worse benign look-alike discrimination |
| `no_rag` | `compliance-kb` | A | lower citation validity |

## 7. Retrieval (minimum bar: Recall@5 before vs after one change)

Benchmark: 110 labelled queries (88 answerable, 22 unanswerable, to test abstention) over 165 passages.

| Pipeline | Recall@1 | Recall@5 | MRR | nDCG@5 | Abstention F1 |
|---|---:|---:|---:|---:|---:|
| BM25 only | 0.852 | 0.875 | 0.891 | 0.838 | 0.870 |
| dense only | 0.761 | 0.799 | 0.799 | 0.771 | 0.727 |
| hybrid RRF | 0.898 | 0.915 | 0.934 | 0.887 | 0.952 |
| hybrid RRF + reranker **(default)** | 0.909 | 0.915 | 0.938 | 0.888 | 0.952 |

- **The "one change".** Adding dense retrieval with RRF to BM25 raised Recall@5 from 0.875 to 0.915. The reranker then raised Recall@1 from 0.898 to 0.909 and MRR from 0.934 to 0.938, with Recall@5 unchanged.
- **RAG review (2026-12-04, `docs/audit/RAG_REVIEW.md`).** The table above was measured on all 110 queries, which the reranker weights, the abstention thresholds and the synonym table had been fit on. On a frozen stratified split (tune 66 / test 44; choices on tune, results on test, paired bootstrap CIs):
  - the hand-weighted reranker was significantly worse than plain RRF on test (nDCG@5 −0.007);
  - no BM25, fusion or bi-encoder setting cleared the decision rule;
  - the MiniLM-L-6 cross-encoder raised test Recall@5 from 0.919 to 0.976 (CI excludes 0; nDCG/MRR not significant, Recall@1 0.914 → 0.857) and its score separates unanswerable queries with a wide margin.
- **New default (Wave 2).** MiniLM-L-6 cross-encoder on a 30-candidate RRF shortlist with cross-encoder-score abstention, and the synonym table off (it overlapped the benchmark). On test: Recall@5 0.976, nDCG@5 0.911, abstention F1 1.000, p95 153 ms on CPU. Without the `[rag]` extra the keyless profile runs (Recall@5 0.938 on test, above the old 0.919); evaluations and CI pin it. Qdrant (docker-compose) returns the same top-20 as exact search on 110/110 queries.
- **Limitation.** The dense arm is LSA, not a learned embedding: no bi-encoder (bge-small, bge-base, multilingual-e5-large) beat it inside hybrid RRF on this 167-passage corpus. The test split has 35 answerable queries, so only differences of about 5 points are detectable.
- **Held-out natural-language check (run once, 2026-12-04).** On 28 unseen natural-language queries, the default pipeline reached only Recall@5 0.161. Only 15 of the 40 labelled passage IDs exist in the current corpus (the set predates corpus v2's IDs). Restricted to the 13 queries with valid labels: Recall@5 0.423, Recall@1 0.308. Benchmark numbers therefore overstate generalisation to new phrasing; the held-out set needs re-labelling against the current corpus (`docs/audit/RAG_REVIEW.md` §10).
- **Also tried and rejected on test:** LLM query rewriting (HyDE, multi-query, step-back), all lower than the default (HyDE and multi-query significantly), and section-anchored digit tokens (hurt the rule engine on dev cases).

## 8. LLM judge calibration — PENDING (human labels)

- **Setup.** The judge (`google/gemini-3.1-flash-lite`, cross-family) scores worksheets on a 7-criterion rubric (G1–G7), with blinding and a position-swap bias test.
- **Packet.** A stratified, blinded 60-worksheet packet is ready (20 dev, 40 held-out).
- **Status.** Annotator rows completed: 0 and 0. Kappa is reported as `awaiting_human_annotations`.
- **To finish.** The guide needs at least 20 human-labelled outputs and Cohen's kappa. Two team members should each score at least 20 worksheets, then run `python -m eval.calibration`.

## 9. Failure analysis

- **Benign look-alikes are the hardest family.** `rule_engine` reaches 34.2% on held-out, and C1/C2 reach 0% on the 3 smoke cases. The systems over-escalate legitimate payroll, marketplace and donation flows when registry evidence is thin. A rejected lesson (`LES-REJ-001`) shows the tempting shortcut, "Pvt Ltd means benign", and why we refused it.
- **C0 misses delayed consolidation.** A fixed window cannot see consolidation outside 14 days, which drives its 57.7% false-close rate. This is the case for signature B.
- **Tool errors in LLM modes.** The tool error rate is 10.9% for C1 and 15.2% for C2 on the smoke slice. Each error returns a structured envelope and the run continues. [TEAM: break these down by error code from the smoke transcripts before the review.]
- **Residual attacks.** 3 of 132 attacks are not blocked at input. None caused a write, because the verifier, RBAC and the gate stop them.

## 10. Limits (stated plainly)

1. All data is synthetic. Performance on real bank traffic has not been measured.
2. C1/C2 numbers come from 10 dev cases with 1 repeat until the held-out LLM run is done.
3. Judge kappa and lesson review are pending human work.
4. The regulatory passages are marked `human_verified: false` until checked against the Gazette, RBI, FIU-IND and FATF originals.
5. India only (INR). The US SAR profile is a proposal (ADR 0001).
6. Decision support only: no autonomous filing, account freezes or guilt assertions.

## 11. Reproduce

```bash
make verify     # ruff, mypy --strict, pytest (383 passed, 4 skipped at 190bfdb), replay + zero-drift gates
make replay     # keyless: E1 smoke + E1 deterministic held-out + E2 + retrieval, regenerates docs/evaluation_report.md
python -m eval.run_eval --config E1   # E3, E4 likewise (needs OPENROUTER_API_KEY)
```
