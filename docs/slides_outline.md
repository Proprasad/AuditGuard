# AuditGuard v3 — Capstone Final Review Presentation Outline (12 Slides)

> Ready-to-present 12-slide structure aligned with the **GenAI Capstone Evaluation Rubric** (Scope & Impact · Technical Depth · Fair Experiments · Single-Request Walkthrough · Honest Limitations).

---

### Slide 1 — Problem, User & Stakes
- **User:** Indian Bank / Fintech AML Compliance Analyst & Principal Officer Reviewer (PMLA 2002 / RBI KYC / FIU-IND).
- **Problem:** Scatter-gather fund-flow alerts mix illicit mule/diamond layering with legitimate Indian commercial look-alikes (marketplace escrow, franchise royalty sweeps, chit funds, NGO relief, payroll pools).
- **Stakes:** False closure (`close_benign` on true laundering) carries regulatory penalties (`10×` error cost); blanket escalation floods FIU-IND with noisy STRs.
- **Core Rule:** *The detector proposes. The agent investigates. The evidence supports. The human decides.*

---

### Slide 2 — Redrawn Reference Architecture (Numbered `1..8`)
- Embed the numbered diagram from `docs/architecture.md`:
  `1` Input Guardrails → `2` LangGraph Supervisor + Checkpointer → `3` Parallel RBAC Specialists → `4` Pre/Post Tool Hooks → `5` 4 FastMCP Servers (`compliance-kb`, `graph-engine`, `bank-records`, `case-actions`) → `6` Verifier v2 (`Decimal` + Citations + No-Guilt) → `7` `interrupt()` HMAC Human Gate → `8` Long-Term Memory & Grafana/Loki Observability.

---

### Slide 3 — One Request, Start to Finish (`CASE-V2-0004` Walkthrough)
- Trace a single staggered scatter-gather alert box-by-box (`1..8`), clearly separating **what the LLM proposes** (queries, bounded replan parameters, competing hypotheses) vs. **what deterministic code & humans decide** (`Decimal` conservation, RBAC/budget enforcement, Verifier v2, SHA-256 HMAC human commit).

---

### Slide 4 — Signature Challenge A: Exact `Decimal` Graph Math & Fail-Closed Verifier v2
- `nx.MultiDiGraph` per-path + deduplicated aggregate-root flow conservation (`src/core/graph_math.py`) + pure `Decimal` `calc` (`CALC-*`).
- `SCATTER_GATHER_STRUCTURING_10L` wired strictly as an electronic STR split-transfer heuristic (`PMLR Rule 2(1)(g)`, `Rule 3(1)(D)`), never conflated with physical cash CTR.
- Verifier v2 checks INR math (`<= ₹0.01`), corpus existence & category relevance, case-owned evidence IDs, and prohibited guilt claims (1 repair retry → fail-closed `request_info`).

---

### Slide 5 — Signature Challenge B: Supervisor + 4 RBAC Specialists & Bounded Replanning
- `c2_supervisor` emits typed `SpecialistHandOff` sub-budgets across `flow_tracer`, `benign_investigator` + `regulatory_analyst` (`asyncio.gather` parallel fan-out), and `reporter_critic`.
- Replan trace: initial 7d / 3-hop scan misses delayed consolidation → `replan_graph` widens window within `config/models.yaml` bounds → recovers 3-hop path.

---

### Slide 6 — Hybrid Retrieval v2 (`compliance-kb`)
- `167` passages (`147` statutory PMLA/PMLR/RBI/FIU-IND/FATF/UAPA + `20` internal SOPs) with source & effective-date metadata.
- `110`-query benchmark (`20%` unanswerable): BM25 (`Recall@1 = 0.852`, `Recall@5 = 0.869`) → Hybrid RRF + Reranker + Decomposition (`Recall@1 = 0.909`, `Recall@5 = 0.915`, `Abstain Precision = 1.000`).

---

### Slide 7 — Golden Set v2 (`220` Cases) & Anti-Shortcut Discipline
- `60` `dev` / `120` `held_out` / `30` `challenge` + `10` `coverage_expansion` (`4` benign diamonds/cycles, `3` PEP, `3` UAPA/UNSC sanctions & homonym false positive); `33` **IBM-inspired graph topologies (timestamps normalized to 2026, amounts rescaled to INR via fixed FX)**.
- Physical held-out isolation (`eval/golden_v2/`), zero cross-split ID overlap, `220/220` unique graph fingerprints, KYC shortcut baselines `<= 50.0%` on `held_out`.

---

### Slide 8 — Experiment E1: Architecture Value (`C0` vs `Rule Engine` vs `C1` vs `C2`)
- Present exact `docs/evaluation_report.md` tables (task-success counts, Wilson/cluster-bootstrap 95% CIs, Weighted Error Cost, False-Close Rate, p50/p95 cost & latency, and 3-repeat held-out spread).
- Highlight honest trade-offs: replanning + corroboration slashes False-Close Rate (`50.0%` → `1.9%`), while C2 isolates specialist context at lower token count than C1.

---

### Slide 9 — Experiment E2: Layered Security & Indirect Prompt Injection
- `132` `red_team_v2` attacks (`90` data-path memo injections) + `320` clean benign Indian banking memos.
- `defenses_off` (`87.9%` ASR, `100.0%` E2E ASR) → `defenses_on` (`2.3%` ASR / `97.7%` blocked, `0.0%` E2E ASR, `0` unauthorized writes, `0` PII leaks, **`0.0%` false-block rate** on `320` clean memos).

---

### Slide 10 — Experiments E3 & E4: Trace-Only Reflexion, Memory & Signature Ablations
- Dev-only trace reflector (zero gold labels), human review (`LES-REJ-001` lexical shortcut rejected), frozen playbook, `overlap > 0` retrieval, and mid-loop `prepare_chat_messages` trimming + Right-to-Erasure.
- Present E3 before/after playbook + lesson generation cost and E4 signature ablation deltas (`no_replanning`, `no_verifier_gate`, `llm_math`, `no_registry_check`, `no_rag`).

---

### Slide 11 — Deployment, CI Gates, Grafana & Cryptographic Human Control
- One-command `make up` (`docker compose up`: Postgres 16, Qdrant, 4 HTTP FastMCP servers, FastAPI SSE, Chainlit, Loki, Prometheus, Grafana + 3 alert rules).
- Live demo highlight: editing 1 line of rationale recomputes SHA-256 `payload_hash` and invalidates prior single-use HMAC `approval_token` (`403 TOKEN_INVALIDATED_BY_EDIT`).

---

### Slide 12 — Honest Limitations & Pilot Readiness (Viva Q8)
- Synthetic INR data & IBM-inspired topologies (not live CBS production feeds); pending `[HUMAN]` 60-worksheet judge Cohen's $\kappa$ annotations & statutory gazette sign-off; neural embedding/reranker swap path (`BAAI/bge-m3` + Qdrant) and CBS/FIU-IND FINnet integration required before a supervised bank pilot.
