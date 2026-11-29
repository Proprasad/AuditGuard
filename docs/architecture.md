# AuditGuard v3 — System, Component, Data-Flow & Database Architecture

> **Core Principle:** *The detector proposes. The agent investigates. The evidence supports. The human decides.*

---

## 1. High-Level System Architecture

```mermaid
flowchart TB
    Analyst["AML Compliance Analyst / Reviewer"] --> UI["Analyst Web Workbench (GET /) / Chainlit UI (:8001)"]
    UI --> API["FastAPI Gateway (:8000)<br/>PBKDF2 Login · HS256 JWT RBAC · Sliding-Window Rate Limit · Read-Only SSE"]
    API --> IG["Input Guardrails<br/>(Unicode/Hinglish Injection Block · Extended PII Scrubbing)"]
    IG --> LG["Compiled LangGraph StateGraph (c0_fixed | rule_engine | c1_single | c2_multi)<br/>AsyncSqliteSaver / AsyncPostgresSaver · recursion_limit · interrupt()"]

    subgraph LLM["Async LLM & Replay Layer (src/llm/)"]
        OR["OpenRouterClient (httpx.AsyncClient)<br/>OpenAI Tool Calling · Transcript JSONL Logging"]
        CS["CassetteStore (--llm live | record | replay | offline)<br/>Deterministic SHA-256 Request Keying"]
    end

    LG <--> OR
    OR <--> CS

    subgraph Core["Pure Domain Core (src/core/)"]
        PC["PolicyConfig & BudgetLedger<br/>(config/models.yaml: 15 calls · USD 0.15 · 3 replans · 2 retries)"]
        GM["MultiDiGraph + Python Decimal Math<br/>(Per-Path + Deduplicated Aggregate-Root Conservation)"]
        CR["Corroboration & Explicit Missing-Data Detector<br/>(Registry Age · 365d Counterparty Cadence · Stale/Missing KYC/External Legs)"]
        VF["Verifier v2 (6 Fail-Closed Checks)<br/>(INR Math <= 0.01 · Citations Exist/Relevant · Registered IDs · Guilt Families)"]
    end

    LG --> PC & CR & VF

    subgraph Persistence["Relational & Memory Store (SQLite WAL | PostgreSQL)"]
        CP["Checkpoints & Durable Events<br/>(thread_checkpoints · investigation_events · .langgraph.sqlite)"]
        OP["Read-Only Operational Tables (?mode=ro)<br/>(banks · customers · commercial_registry · accounts · transactions · alerts)"]
        CM["Write-Scoped Case Repo (SQL Authorizer)<br/>(worksheets · approval_tokens · cases · audit_logs)"]
        LTM["Long-Term Memory & Trace-Only Reflexion<br/>(entity_profiles · case_episodes · reflexion_playbook · users)"]
    end

    LG <--> CP
    LG <--> LTM

    LG --> Hooks["Pre-Tool Hooks (Per-Agent RBAC · Policy Bounds · BudgetLedger)<br/>Post-Tool Hooks (Extended PII Masking · XML-Escaped untrusted_data · Injection Withholding)"]

    subgraph MCP["4 Typed FastMCP Servers via fastmcp.Client (In-Memory | Streamable HTTP /mcp)"]
        S1["compliance-kb (READ — Retrieval v2)<br/>167 Passages (165 Passages Base + 2 Sanctions) · BM25 + Dense SVD + RRF + Reranker + Abstention"]
        S2["graph-engine (COMPUTE)<br/>nx.MultiDiGraph + Aggregate-Root Decimal Conservation & Run Diff"]
        S3["bank-records (READ-ONLY)<br/>?mode=ro + query_only + 5s Deadline (<=200 rows) + Counterparty History"]
        S4["case-actions (WRITE - GATED)<br/>Idempotent Draft + Server Verifier + Single-Use HMAC Commit"]
    end

    Hooks --> S1 & S2 & S3 & S4
    S2 --> GM
    S3 --> OP
    S4 --> CM
    LG --> Gate{"LangGraph human_gate<br/>interrupt() + Single-Use HMAC Token"}
    Gate -->|"Approve (Exact SHA-256 + Single-Use Token + Active Interrupt)"| S4
    Gate -->|"Edit (Restricted Fields -> Re-Verify -> New SHA-256 & Token)"| VF
    Gate -->|"Reject"| CM
```

---

## 2. Component Responsibilities & Separation of Concerns

| Layer | Module(s) | Responsibility | Enforced Invariant |
|---|---|---|---|
| **Pure Core** | [canonical.py](../src/core/canonical.py), [policy.py](../src/core/policy.py), [graph_math.py](../src/core/graph_math.py), [corroboration.py](../src/core/corroboration.py), [scoring.py](../src/core/scoring.py), [investigation_contracts.py](../src/core/investigation_contracts.py), [claims.py](../src/core/claims.py), [verifier.py](../src/core/verifier.py), [adapters.py](../src/core/adapters.py) | Framework-free `Decimal` types, canonical SHA-256 hashing, `PolicyConfig` & thread-safe `BudgetLedger`, `nx.MultiDiGraph` per-path & deduplicated aggregate-root flow math, registration corroboration & missing-data detection, claim-level grounding & case-ownership checks, and Verifier v2 (fail-closed checks). | Zero `fastapi`, `fastmcp`, or LLM SDK imports; zero `float` currency math; INR grounding within ₹0.01; wrong-case evidence rejected. |
| **Async LLM & Replay** | [client.py](../src/llm/client.py), [replay.py](../src/llm/replay.py), [schemas.py](../src/llm/schemas.py) | Async OpenRouter tool-calling client with PII-redacted transcript logging (`runs/<run_id>/transcripts.jsonl`) and deterministic SHA-256 `CassetteStore` for keyless CI replay. | Every LLM call logs model, tokens, USD cost, and latency; `--llm replay` fails closed on cassette miss. |
| **Agent Orchestration** | [graph.py](../src/agent/graph.py), [loop.py](../src/agent/loop.py), [c2_loop.py](../src/agent/c2_loop.py), [c2_routing.py](../src/agent/c2_routing.py), [c2_stages.py](../src/agent/c2_stages.py), [hypothesis_eval.py](../src/agent/hypothesis_eval.py), [replanning.py](../src/agent/replanning.py), [tools.py](../src/agent/tools.py), [nodes.py](../src/agent/nodes.py), [gathering.py](../src/agent/gathering.py), [c0_fixed.py](../src/agent/c0_fixed.py), [rule_engine.py](../src/agent/rule_engine.py) | Compiled multi-stage LangGraph `StateGraph` across `c0_fixed`, `rule_engine`, `c1_single` (`agent_loop -> hypothesis_evaluation -> human_gate`), and `c2_multi` (`supervisor_plan -> flow_tracer -> parallel_specialists -> hypothesis_evaluation -> supervisor_replan_check -> [flow_replan | reporter_critic] -> human_gate`); supervisor routing with mandatory coverage & critic budget reserve; competing hypothesis evaluation; independent critic; structured `ReplanRecord` comparisons; native `interrupt()` before commit. | `recursion_limit` bound to `max_replans`; initial paths preserved across replans; per-stage durable checkpointing with zero duplicate side effects on resume; fail-closed verifier repair retries (`<= 2`) before `human_gate`. |
| **Guardrails & FastMCP Fleet** | [guardrails.py](../src/guardrails/guardrails.py), [hooks.py](../src/guardrails/hooks.py), [client.py](../src/mcp_servers/client.py), [compliance_kb.py](../src/mcp_servers/compliance_kb.py), [graph_engine.py](../src/mcp_servers/graph_engine.py), [bank_records.py](../src/mcp_servers/bank_records.py), [case_actions.py](../src/mcp_servers/case_actions.py) | Unicode/homoglyph/multilingual injection detection, extended Indian PII masking, per-agent RBAC allow-lists, Retrieval v2 (167 passages — 165 base + 2 UAPA/RBI Para 51 sanctions screening clauses, 4 pipelines, abstention, `source_type` filter), and 4 typed FastMCP servers. | Read-only SQLite URI on `bank-records`; SQL write-scope authorizer on `case-actions`; XML-escaped `<untrusted_data>` tags; `eval/golden_v2/{held_out,challenge,coverage_expansion}/` and external `exports/` inaccessible to runtime code. |
| **Presentation & API** | [main.py](../src/api/main.py), [auth.py](../src/api/auth.py), [users.py](../src/api/users.py), [ratelimit.py](../src/api/ratelimit.py), `src/api/routes/*`, `src/api/services/*` | Modular FastAPI routers, PBKDF2 login, HS256 JWT RBAC (`analyst`, `senior_reviewer`, `admin`) with `jti` logout revocation, read-only SSE replay, restricted edits, atomic single-winner approval (`409 INTERRUPT_NOT_ACTIVE` fail-closed), and transactional Right-to-Erasure. | `AUTH_REQUIRED=true` by default; `reviewer_id` derived strictly from `jwt.sub`; `/metrics` bearer-token protected. |
| **Evaluation, Judge & Reporting** | [run_eval.py](../eval/run_eval.py), [red_team_runner.py](../eval/red_team_runner.py), [retrieval_eval.py](../eval/retrieval_eval.py), [judge.py](../eval/judge.py), [calibration.py](../eval/calibration.py), [stats.py](../eval/stats.py), [verify_gates.py](../eval/verify_gates.py), [report.py](../eval/report.py) | YAML-honoured concurrent E1–E4 harness, Wilson & 10k cluster-bootstrap 95% CIs, exact McNemar, anti-shortcut baselines, cross-family Gemini judge (`G1`–`G7`), CI zero-drift & smoke-replay gates, and programmatic `docs/evaluation_report.md` generation from `summary.json` only. | Held-out gold labels stripped before passing cases to agents; missing YAML metrics raise `NotImplementedError` / `VerificationGateError`. |

---

## 3. End-to-End Investigation & Cryptographic Approval Lifecycle

```mermaid
sequenceDiagram
    participant Analyst
    participant API as FastAPI Router + Services
    participant Graph as Compiled LangGraph (c0/rule/c1/c2)
    participant LLM as OpenRouterClient / CassetteStore
    participant MCP as FastMCP Fleet (fastmcp.Client)
    participant Ver as Verifier v2 (Fail-Closed)
    participant DB as SQLite WAL / PostgreSQL

    Analyst->>API: POST /api/v1/auth/token (username, password)
    API-->>Analyst: HS256 Bearer JWT (sub, role, jti)
    Analyst->>API: POST /api/v1/investigations (alert_id, mode)
    API->>DB: Register Checkpoint + "started" Event
    Analyst->>API: GET /api/v1/investigations/{thread_id}/stream (Bearer JWT)
    Graph->>MCP: bank-records.get_alert_context + graph-engine.find_candidate_fund_flows
    Graph->>MCP: KYC + Commercial Registry + get_counterparty_history(365d) + compliance-kb.search_regulations
    opt C1 / C2 LLM Tool Loop (or Bounded Replan)
        Graph->>LLM: Chat + Tool Schemas (RBAC-scoped)
        LLM-->>Graph: Tool Calls (replan_graph / compute_flow_conservation / calc / finish)
        Graph->>MCP: Execute Bounded Tools via GuardedToolbox
    end
    Graph->>Ver: verify_worksheet(candidate, evidence_registry, corpus_ids, calc_log)
    Ver-->>Graph: Passed (or up to 2 Repair Retries -> Fail-Closed request_info)
    Graph->>MCP: case-actions.draft_disposition_report (Idempotent + Server-Side Re-Verify)
    Graph->>DB: Suspend at human_gate interrupt() + Issue Single-Use Token T1 (Hash H1)
    API-->>Analyst: Live SSE Events -> interrupt_required (H1, T1)
    opt Reviewer Edits Rationale / Disposition
        Analyst->>API: POST /decision (action="edit", edit={...})
        API->>Ver: Re-Verify against Stored evidence_registry
        API->>DB: Bump Revision -> Supersede T1 -> Issue Fresh Token T2 (Hash H2)
        API-->>Analyst: interrupt_required (H2, T2)
    end
    Analyst->>API: POST /decision (action="approve", approved_hash=H2, approval_token=T2)
    API->>MCP: case-actions.submit_case_disposition(worksheet_id, T2, reviewer=jwt.sub)
    MCP->>DB: Verify Active Interrupt + Atomic Consume T2 + INSERT cases + audit_logs
    API->>Graph: Command(resume={"action": "approve"}) -> END
    API-->>Analyst: HTTP 200 committed (CASE-DISP-*, AUD-*)
```

---

## 4. Live C1 & C2 Multi-Stage LangGraph Orchestration Topology

```mermaid
flowchart LR
    subgraph C1["C1 Single-Agent ReAct (build_llm_c1_graph)"]
        C1S["START"] --> C1L["agent_loop<br/>Iterative ReAct · RBAC Tools · calc · replan_graph · Verifier Repair"]
        C1L --> C1H["hypothesis_evaluation<br/>Competing Hypotheses · Claim Grounding · CriticAssessment"]
        C1H --> C1G["human_gate (interrupt)"]
        C1G --> C1C["commit_disposition -> END"]
    end

    subgraph C2["C2 Multi-Agent Checkpointed Team (build_llm_c2_graph)"]
        C2S["START"] --> SP["supervisor_plan<br/>RoutingPlan · Mandatory Coverage · Reserved Critic Budget"]
        SP --> FT["flow_tracer<br/>bank-records + graph-engine"]
        FT --> PS["parallel_specialists (asyncio.gather)<br/>benign_investigator + regulatory_analyst"]
        PS --> HE["hypothesis_evaluation<br/>Competing Hypotheses · EvidenceClaims · Contradictions"]
        HE --> RC["supervisor_replan_check"]
        RC -->|"proposed_params != None"| FR["flow_replan<br/>ReplanRecord + Before/After Comparison"]
        FR --> HE
        RC -->|"no replan"| CR["reporter_critic<br/>Independent CriticAssessment + finish + Verifier v2"]
        CR --> C2G["human_gate (interrupt)"]
        C2G --> C2C["commit_disposition -> END"]
    end
```

---

## 5. One Request, Start to Finish (Numbered `1..8` Walkthrough)

Consider an ambiguous scatter-gather alert (`ALT-D0004`, `INR 28,40,000.00` dispersed across 4 intermediaries with consolidation delayed 19 days):

1. **Authenticated Intake & Input Guardrails (`src/api/routes/investigations.py`, `src/guardrails/guardrails.py`):** An authenticated `analyst` or `admin` submits `POST /api/v1/investigations` (`mode="c2_multi"`). Input guardrails validate the alert ID, scrub any PII in notes, and open a read-only SSE event stream.
2. **Supervisor Planning & Memory Retrieval (`supervisor_plan` in `src/agent/c2_stages.py`):** LangGraph loads prior approved customer episodes (`retrieve_entity_memory`) and relevant frozen Reflexion lessons (`retrieve_top_lessons`, `overlap > 0`), then `c2_supervisor` emits a typed `InvestigationPlan` and 4 `SpecialistHandOff` sub-budgets within the `15`-call / \$0.15 `BudgetLedger`.
3. **Flow Tracer & Pre/Post Tool Hooks (`flow_tracer` + `src/guardrails/hooks.py`):** `flow_tracer` calls `get_alert_context` and `find_candidate_fund_flows` (`time_window_days=7, max_hops=3`). `pre_tool_hook` enforces RBAC and bounds; `post_tool_hook` masks PAN/Aadhaar/phone/account PII, withholds any memo prompt injections, and XML-escapes external text in `<untrusted_data>`. The initial 7-day scan returns `0` multi-hop paths.
4. **Parallel Benign & Regulatory Specialists (`parallel_specialists` via `asyncio.gather`):** `benign_investigator` checks `get_kyc_profile`, `check_commercial_registry`, and 365-day `get_counterparty_history`; in parallel, `regulatory_analyst` queries `compliance-kb` (`search_regulations` with BM25 + SVD dense + RRF + reranker + compound query decomposition), retrieving exact PMLA/PMLR/RBI/FIU-IND clause IDs.
5. **Contradiction Detection & Bounded Replanning (`supervisor_replan_check` → `flow_replan`):** Seeing high-value scatter outflows with `0` 7-day consolidation and uncorroborated mule KYC, the supervisor triggers `flow_replan` (`time_window_days=21, max_hops=4, amount_tolerance="0.15"`), uncovering the delayed 3-hop consolidation path and logging a `ReplanRecord` + exact `Decimal` `compute_flow_conservation`.
6. **Reporter Critic & Fail-Closed Verifier v2 (`reporter_critic` + `src/core/verifier.py`):** `reporter_critic` uses pure `Decimal` `calc` (`CALC-*`), synthesizes competing `suspicious` and `benign` hypotheses + explicit `missing_evidence`, and calls `finish`. `verify_worksheet` checks every prose INR figure (`<= ₹0.01`), every cited passage ID, evidence ownership, and zero criminal guilt language (allowing at most 1 repair retry before fail-closed downgrade to `request_info`), then persists the draft via `case-actions.draft_disposition_report`.
7. **Cryptographic Human Gate (`human_gate` `interrupt()` + `src/api/services/approval.py`):** Execution pauses at LangGraph `interrupt()`. A `senior_reviewer` or `admin` inspects the worksheet and either **Approves** (consuming a single-use HMAC-SHA256 `approval_token` bound to exact SHA-256 `payload_hash`), **Edits** (re-running Verifier v2, computing a new `payload_hash`, and voiding all prior tokens via `TOKEN_INVALIDATED_BY_EDIT`), or **Rejects**.
8. **Atomic Case Commit, Long-Term Memory & Observability (`commit_disposition` + Grafana/Loki):** `Command(resume=...)` invokes `case-actions.submit_case_disposition`, atomically inserting into `cases` + `audit_logs`, updating `LongTermMemoryStore` (`entity_profiles` + `case_episodes`, erasable via `DELETE /api/v1/memory/{customer_id}`), and exporting Prometheus latency/cost/error metrics + PII-redacted Loki logs.

---

## 6. FastMCP & Agent Tool Catalogue (Typed Schemas & Read/Write Access)

Every tool is typed with `StrictModel` (`extra="forbid"`), tagged `read` or `write` (`TOOL_ACCESS_MODES` in `src/agent/tool_schemas.py` + `ToolAnnotations.read_only_hint` on every `@mcp.tool`), and restricted by `AGENT_TOOL_ALLOWLIST` (`src/guardrails/hooks.py`):

| Server / Layer | Tool Name | Access | Input Schema (`StrictModel`) | Output / Error Contract | Permitted C2 Role(s) |
|---|---|---|---|---|---|
| `compliance-kb` | `search_regulations` | `read` | `SearchRegulationsInput(query, top_k, decompose, mode, source_type)` | `SearchRegulationsOutput(clauses, retrieval_method, abstained)` | `regulatory_analyst` |
| `compliance-kb` | `get_clause_by_id` | `read` | `GetClauseInput(clause_id)` | Clause dict or `CLAUSE_NOT_FOUND` | `regulatory_analyst` |
| `graph-engine` | `find_candidate_fund_flows` | `read` | `FindCandidateFlowsInput(root_account, transactions, time_window_days, max_hops, amount_tolerance, min_intermediaries)` | `FindCandidateFlowsOutput(calc_id, paths, graph_stats)` or `POLICY_BOUNDS_EXCEEDED` | `flow_tracer`, `reporter_critic` |
| `graph-engine` | `compute_flow_conservation` | `read` | `FlowConservationInput(paths, amount_tolerance)` | `FlowConservationOutput` (per-path & deduplicated aggregate-root `Decimal` totals) | `flow_tracer`, `reporter_critic` |
| `graph-engine` | `compare_graph_runs` | `read` | `CompareGraphRunsInput(run_a, run_b)` | `CompareGraphRunsOutput(new_paths_in_b, param_delta, recommendation)` | `flow_tracer`, `reporter_critic` |
| `bank-records` | `get_alert_context` | `read` | `GetAlertContextInput(alert_id)` | Seed/network accounts & txns or `INVALID_ALERT_ID` | `flow_tracer` |
| `bank-records` | `get_account_transactions` | `read` | `GetAccountTransactionsInput(account_id, days_back, limit<=200)` | Bounded account txns (`?mode=ro`, 5s deadline) | `flow_tracer`, `benign_investigator` |
| `bank-records` | `get_kyc_profile` | `read` | `GetKYCProfileInput(account_id)` | `KYC-*` profile (`pep_flag`, `sanctions_flag`, income, risk) or `ACCOUNT_NOT_FOUND` | `benign_investigator` |
| `bank-records` | `get_counterparty_history` | `read` | `GetCounterpartyHistoryInput(account_id, counterparty_id, days_back)` | `CP-*` historical transfer count & `Decimal` volume | `benign_investigator` |
| `bank-records` | `check_commercial_registry` | `read` | `CheckCommercialRegistryInput(entity_name, account_id)` | `REGISTRY-*` GST/MCA/80G/Chit status & `registered_since` | `benign_investigator` |
| `local` | `calc` | `read` | `CalcInput(op: sum\|diff\|pct\|compare, values: list[str], label)` | Exact `Decimal` result + `CALC-*` evidence ID | `flow_tracer`, `benign_investigator`, `reporter_critic` |
| `local` | `replan_graph` | `read` | `ReplanGraphInput(time_window_days, max_hops, amount_tolerance, reason)` | Consumes 1 replan slot, rescans graph, records `ReplanRecord` | `flow_tracer` |
| `local` | `finish` | `read` | `FinishInvestigationInput(recommended_disposition, confidence_score, recommendation_rationale, suspicious_hypothesis, benign_hypothesis, missing_evidence, regulatory_citations)` | Validated by `verify_worksheet` before calling `draft_disposition_report` | `reporter_critic` |
| `case-actions` | `draft_disposition_report` | `write` | `DraftDispositionInput(...)` | Idempotent `DWS-*` draft + server-side Verifier v2 + SHA-256 `payload_hash` | `reporter_critic` *(write-only)* |
| `case-actions` | `submit_case_disposition` | `write` | `SubmitCaseDispositionInput(worksheet_id, approval_token, reviewer_id, reviewer_notes, thread_id)` | Atomic `CASE-DISP-*` + `AUD-*` commit (`has_human_approval_token=True` required) | `reporter_critic` *(post-`interrupt()` gate only)* |
