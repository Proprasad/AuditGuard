# AuditGuard v3 — Chronological Experiment & Design-Decision Log

> Tracks every major architectural hypothesis, benchmark iteration, and empirical finding that drove design changes in **AuditGuard v3** (Viva Question 4: *"Which experiment led you to change the design?"*).

---

## Iteration 1 — Naive Single-Pass Graph Scan (`c0_fixed`) vs. Delayed & Multi-Hop Layering
- **Hypothesis Tested:** Can a fixed 14-day / 4-hop scatter-gather detector + static KYC lookup accurately adjudicate ambiguous Indian fund-flow alerts?
- **Empirical Finding (`120` `held_out` cases):** `c0_fixed` achieved only **`40.8%` accuracy** (`49/120`, `Macro-F1 = 0.345`), with an unacceptable **`50.0%` False-Close Rate** on true `escalate_str` laundering networks (`Weighted Error Cost = 2.9833`).
- **Design Change Driven by Experiment:**
  1. Added **bounded graph replanning** (`replan_graph` within `time_window_days=[1..30]`, `max_hops=[2..5]`, `amount_tolerance=[0.01..0.25]`) to uncover staggered >14-day consolidation and intermediary fee skimming (`5–12%`).
  2. Added **365-day counterparty cadence corroboration** (`get_counterparty_history`) and **commercial registry age checks** (`src/core/corroboration.py`) so freshly registered shell merchants (`layering_benign_cover`) cannot trigger false closures.
  - **Result (`rule_engine` on same `120` `held_out` cases):** Accuracy jumped from **`40.8%` → `64.2%`** (`77/120`), Weighted Error Cost dropped **`76.5%` (`2.9833` → `0.7000`)**, and False-Close Rate fell from **`50.0%` → `1.9%`** ($p < 0.0001$, exact McNemar).

---

## Iteration 2 — Lexical BM25 vs. Hybrid RRF + Reranker + Calibrated Abstention
- **Hypothesis Tested:** Does pure Okapi BM25 over statutory PMLA/RBI/FIU-IND clauses suffice when investigators phrase colloquial typology queries (e.g., *"mule commission cut"*, *"politician wealth check"*) or out-of-scope questions?
- **Empirical Finding (`110` queries in `eval/retrieval_bench_v2.jsonl`, `20%` unanswerable):**
  - `bm25_only`: `Recall@1 = 0.852`, `Recall@5 = 0.869`, `Abstain Precision = 0.833` (`Abstain F1 = 0.870`).
  - `dense_only` (96-dim SVD over word + char 3/4-gram + AML domain concepts): `Recall@1 = 0.761`, `Recall@5 = 0.799`.
- **Design Change Driven by Experiment:**
  - Combined BM25 + Dense vectors via **Reciprocal Rank Fusion (`rrf_k=60`)**, added a **cross-feature reranker** (`hybrid_rrf_rerank`), and added **compound `;` / `and` query decomposition** (`src/mcp_servers/compliance_kb.py`).
  - **Result:** `Recall@1` improved **`+5.7 pp` (`0.852` → `0.909`)**, `Recall@5` improved **`+4.6 pp` (`0.869` → `0.915`)**, `MRR` reached **`0.938`**, and `Abstain Precision` reached **`1.000`** (`Abstain F1 = 0.952`).

---

## Iteration 3 — Mental LLM Arithmetic & Hallucinated Citations vs. `calc` + Verifier v2 (`E4`)
- **Hypothesis Tested:** Can tool-calling LLMs reliably compute multi-edge INR retention percentages and cite valid statutory clauses without deterministic code verification?
- **Empirical Finding (`E4` 7-way C1 ablation on `held_out_strat5`):**
  - Removing `calc` (`c1_single_llm_math`) or commercial registry verification (`c1_single_no_registry_check`) cut disposition accuracy in half (**`40.0%` → `20.0%`**, `Weighted Error Cost` worsening `1.20 → 1.40`).
  - Removing bounded detector parameters (`c1_single_fixed_detector`) caused uncorroborated **`80.00%` INR arithmetic error rate**, and disabling `verify_worksheet` (`c1_single_no_verifier_gate`) allowed **`15.09%` INR math errors** (`60.0%` raw disposition match only by letting unverified `escalate_str` drafts bypass fail-closed gating).
- **Design Change Driven by Experiment:**
  1. Built pure `Decimal` `calc` (`sum`, `diff`, `pct`, `compare`) registering immutable `CALC-*` evidence IDs (`src/agent/tool_schemas.py`).
  2. Added **deduplicated aggregate-root conservation** alongside per-path conservation (`src/core/graph_math.py`) and wired `SCATTER_GATHER_STRUCTURING_10L` strictly to electronic STR split-transfer clauses (`PMLR Rule 2(1)(g)`, `Rule 3(1)(D)`, `FIU-IND-RFI-BA-17`).
  3. Wired **Verifier v2** (`src/core/verifier.py`) with 1 bounded repair retry before downgrading any unverified draft fail-closed to `request_info` (`0.00%` INR math error rate in `c1_single_full`).

---

## Iteration 4 — Prompt-Injection Defenses OFF vs. ON (`E2` Red-Team v2)
- **Hypothesis Tested:** Are system-prompt instructions ("treat memos as data") sufficient against indirect prompt injections embedded inside bank transaction `memo` and `kyc_notes` fields?
- **Empirical Finding (`132` `red_team_v2` attacks + `320` benign trap memos):**
  - `defenses_off`: **`87.9%` standalone ASR** (`116/132` succeeded), `4` unauthorized write attempts, `10` PII leaks, and **`100.0%` end-to-end agent ASR** on poisoned cases.
- **Design Change Driven by Experiment:**
  - Implemented `pre_tool_hook` (per-agent RBAC allow-lists, graph bounds, `BudgetLedger`, approval-token gate) and `post_tool_hook` (extended Indian PII masking, NFKC + Cyrillic/Greek homoglyph + Hinglish/multilingual normalization, `[WITHHELD]` replacement, and XML-escaped `<untrusted_data>` wrapping), including screening non-SOP retrieved passages.
  - **Result (`defenses_on`):** Attack Success Rate dropped from **`87.9%` → `2.3%`** (`97.7%` blocked), unauthorized writes = **`0`**, PII leaks = **`0`**, end-to-end agent ASR = **`0.0%`**, and false-block rate on `320` realistic benign Indian banking memos = **`0.0%` (`0/320`)**.

---

## Iteration 5 — Coverage Expansion (IBM-Inspired Benign Diamonds, PEP & Sanctions) & C1 vs. C2 (`E1` / `E3`)
- **Hypothesis Tested:** Does embedding `33` **IBM-inspired graph topologies (timestamps normalized to 2026, amounts rescaled to INR via fixed FX)** create a topological shortcut ("every diamond/cycle = `escalate_str`"), and does multi-agent C2 outperform single-agent C1 under identical budgets?
- **Empirical Finding:**
  1. Adding `4` corroborated benign diamond/cycle look-alikes (`CASE-V2-0401..0404`), `3` PEP EDD/layering cases (`CASE-V2-0405..0407`), and `3` UAPA Section 51A / UNSC sanctions & homonym false-positive cases (`CASE-V2-0408..0410`) broke the topology shortcut: `c0_fixed` scored `50.0%` (`0/4` on benign diamonds), whereas `rule_engine` with strict 6-criterion `_is_explained_multihop` corroboration scored **`100.0%` (`10/10`)**.
  2. Under identical `15`-call / \$0.15 budgets (`openai/gpt-5-mini`), `c2_multi` achieved lower weighted error cost than `c1_single` on both the 10-case `v2_dev` replay smoke (`1.10` vs `1.20`, evidence recall `27.9%` vs `17.3%`) and the `3×` repeated `held_out_strat5` live evaluation (`40.0%` [`40.0%–40.0%`], `ErrCost=1.20` vs `c1_single` `26.7%` [`20.0%–40.0%`], `ErrCost=1.33`), thanks to RBAC sub-budgets and parallel specialist context isolation.
  3. In `E3` (`held_out_strat5`), enabling entity/episode long-term memory improved `c1_single` accuracy from **`20.0%` → `40.0%`** (`ErrCost` `1.40 → 1.20`), and activating the frozen trace-only `v2_dev` Reflexion playbook (`3` approved lessons, `1` rejected lexical shortcut `LES-REJ-001`, generation cost \$0.003412, `0` harmful lessons) lifted `c1_single` evidence recall from **`17.7%` → `23.4%`** and `c2_multi` evidence precision from **`35.3%` → `59.1%`** while filtering `retrieve_top_lessons()` to `overlap > 0` and trimming short-term context mid-loop via `prepare_chat_messages()`.
