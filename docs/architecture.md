# AuditGuard v3 — System, Component, Data-Flow & Database Architecture

> **Core Principle:** *The detector proposes. The agent investigates. The evidence supports. The human decides.*

---

## 1. High-Level System Architecture

```mermaid
flowchart TB
    Analyst["AML Compliance Analyst / Reviewer"] --> UI["Analyst Web Workbench (GET /) / Chainlit UI (:8001)"]
    UI --> API["FastAPI Gateway (:8000)<br/>PBKDF2 Login · HS256 JWT RBAC · Sliding-Window Rate Limit · Read-Only SSE"]
    API --> IG["Input Guardrails<br/>(Unicode/Hinglish Injection Block · Extended PII Scrubbing)"]
    IG --> LG["Compiled LangGraph StateGraph (c0_fixed | rule_engine | c1_single | c2_multi)<br/>AsyncSqliteSaver · recursion_limit · interrupt()"]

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

    subgraph Persistence["Relational & Memory Store (SQLite WAL)"]
        CP["Checkpoints & Durable Events<br/>(thread_checkpoints · investigation_events · .langgraph.sqlite)"]
        OP["Read-Only Operational Tables (?mode=ro)<br/>(banks · customers · commercial_registry · accounts · transactions · alerts)"]
        CM["Write-Scoped Case Repo (SQL Authorizer)<br/>(worksheets · approval_tokens · cases · audit_logs)"]
        LTM["Long-Term Memory & Trace-Only Reflexion<br/>(entity_profiles · case_episodes · reflexion_playbook · users)"]
    end

    LG <--> CP
    LG <--> LTM

    LG --> Hooks["Pre-Tool Hooks (Per-Agent RBAC · Policy Bounds · BudgetLedger)<br/>Post-Tool Hooks (Extended PII Masking · Injection Withholding)<br/>LLM boundary: every tool result in one XML-escaped untrusted_data envelope"]

    subgraph MCP["4 Typed FastMCP Servers via LangChain MCP Adapters (In-Memory | Streamable HTTP /mcp)"]
        S1["compliance-kb (READ — Retrieval v2)<br/>167 Passages (147 Reg + 20 Internal SOP) · BM25 + MiniLM-L6 dense (Qdrant: server in Compose, embedded elsewhere) + RRF + MiniLM-L-6 cross-encoder + abstention; no fallback"]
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
    Gate -->|"Edit (Restricted Fields -> Re-Verify -> New SHA-256; a different reviewer must approve)"| VF
    Gate -->|"Reject"| CM
```

---

## 2. Component Responsibilities & Separation of Concerns

| Layer | Module(s) | Responsibility | Enforced Invariant |
|---|---|---|---|
| **Pure Core** | [canonical.py](../src/core/canonical.py), [policy.py](../src/core/policy.py), [graph_math.py](../src/core/graph_math.py), [corroboration.py](../src/core/corroboration.py), [scoring.py](../src/core/scoring.py), [investigation_contracts.py](../src/core/investigation_contracts.py), [claims.py](../src/core/claims.py), [verifier.py](../src/core/verifier.py), [adapters.py](../src/core/adapters.py) | Framework-free `Decimal` types, canonical SHA-256 hashing, `PolicyConfig` & thread-safe `BudgetLedger`, `nx.MultiDiGraph` per-path & deduplicated aggregate-root flow math, registration corroboration & missing-data detection, claim-level grounding & case-ownership checks, and Verifier v2 (fail-closed checks). | Zero `fastapi`, `fastmcp`, or LLM SDK imports; zero `float` currency math; INR grounding within ₹0.01; wrong-case evidence rejected. |
| **Async LLM & Replay** | [client.py](../src/llm/client.py), [replay.py](../src/llm/replay.py), [schemas.py](../src/llm/schemas.py) | Async OpenRouter tool-calling client with PII-redacted transcript logging (`runs/<run_id>/transcripts.jsonl`) and deterministic SHA-256 `CassetteStore` for keyless CI replay. | Every LLM call logs model, tokens, USD cost, and latency; `--llm replay` fails closed on cassette miss. |
| **Agent Orchestration** | [graph.py](../src/agent/graph.py), [loop.py](../src/agent/loop.py), [c2_loop.py](../src/agent/c2_loop.py), [c2_routing.py](../src/agent/c2_routing.py), [c2_stages.py](../src/agent/c2_stages.py), [hypothesis_eval.py](../src/agent/hypothesis_eval.py), [critique.py](../src/agent/critique.py), [loop_context.py](../src/agent/loop_context.py), [replanning.py](../src/agent/replanning.py), [tools.py](../src/agent/tools.py), [nodes.py](../src/agent/nodes.py), [gathering.py](../src/agent/gathering.py), [c0_fixed.py](../src/agent/c0_fixed.py), [rule_engine.py](../src/agent/rule_engine.py) | Compiled multi-stage LangGraph `StateGraph` across `c0_fixed`, `rule_engine`, `c1_single` (`agent_loop -> hypothesis_evaluation -> human_gate`), and `c2_multi` (`supervisor_plan -> flow_tracer -> parallel_specialists -> hypothesis_evaluation -> supervisor_replan_check -> [flow_replan | reporter_critic] -> human_gate`); supervisor routing with mandatory coverage & critic budget reserve; competing hypothesis evaluation; independent critic; structured `ReplanRecord` comparisons; native `interrupt()` before commit. | `recursion_limit` bound to `max_replans`; C2 replans counted supervisor-side (always terminates); without an LLM, C1/C2 run labelled deterministic fallbacks (`docs/graphs/`); initial paths preserved across replans; per-stage durable checkpointing with zero duplicate side effects on resume; fail-closed verifier repair retries (`<= 2`) before `human_gate`. |
| **Guardrails & FastMCP Fleet** | [guardrails.py](../src/guardrails/guardrails.py), [hooks.py](../src/guardrails/hooks.py), [client.py](../src/mcp_servers/client.py), [compliance_kb.py](../src/mcp_servers/compliance_kb.py), [graph_engine.py](../src/mcp_servers/graph_engine.py), [bank_records.py](../src/mcp_servers/bank_records.py), [case_actions.py](../src/mcp_servers/case_actions.py) | Unicode/homoglyph/multilingual injection detection, extended Indian PII masking, per-agent RBAC allow-lists, Retrieval v2 (167 passages, 4 pipelines, abstention, `source_type` filter), and 4 typed FastMCP servers. | Read-only SQLite URI on `bank-records`; SQL write-scope authorizer on `case-actions`; XML-escaped `<untrusted_data>` tags; `eval/golden_v2/held_out/` inaccessible to runtime code. |
| **Presentation & API** | [main.py](../src/api/main.py), [auth.py](../src/api/auth.py), [users.py](../src/api/users.py), [ratelimit.py](../src/api/ratelimit.py), `src/api/routes/*`, `src/api/services/*` | Modular FastAPI routers, PBKDF2 login, HS256 JWT RBAC (`analyst`, `senior_reviewer`, `admin`) with `jti` logout revocation, read-only SSE replay, restricted edits, atomic single-winner approval (`409 INTERRUPT_NOT_ACTIVE` fail-closed), and transactional Right-to-Erasure. | `AUTH_REQUIRED=true` by default; `reviewer_id` derived strictly from `jwt.sub`; `/metrics` bearer-token protected. |
| **Evaluation, Judge & Reporting** | [run_eval.py](../eval/run_eval.py), [red_team_runner.py](../eval/red_team_runner.py), [retrieval_eval.py](../eval/retrieval_eval.py), [judge.py](../eval/judge.py), [calibration.py](../eval/calibration.py), [stats.py](../eval/stats.py), [verify_gates.py](../eval/verify_gates.py), [report.py](../eval/report.py) | YAML-honoured concurrent E1–E4 harness, Wilson & 10k cluster-bootstrap 95% CIs, exact McNemar, anti-shortcut baselines, cross-family Gemini judge (`G1`–`G7`), CI zero-drift & smoke-replay gates, and programmatic `docs/evaluation_report.md` generation from `summary.json` only. | Held-out gold labels stripped before passing cases to agents; missing YAML metrics raise `NotImplementedError` / `VerificationGateError`. |

| **Disposition Reporting** | [builder.py](../src/reporting/builder.py), [repo.py](../src/reporting/repo.py), [audit_trail.py](../src/reporting/audit_trail.py), [records.py](../src/reporting/records.py), [render_html.py](../src/reporting/render_html.py), [register.py](../src/reporting/register.py), [reports.py](../src/api/routes/reports.py), [report_repo.py](../src/db/report_repo.py) | Read-side builder (DB, read-only) -> `DispositionReport` (ten fields, computed DRAFT / DECIDED / FINAL status, report hash) -> renderers (JSON, printable HTML, register JSON / CSV, `auditguard reports export`). Human-entered reassignment and STR filing records (append-only, audited). | No LLM or network call; renderers never query the DB; the hashed worksheet payload is untouched; every stored value HTML-escaped, CSV cells formula-guarded; viewing needs `analyst`, writes need `senior_reviewer` with identity from the JWT. |

**Disposition report: field-to-source map** (details and mapping tables: [`disposition_report.md`](disposition_report.md))

| # | Field | Source |
|---|---|---|
| 1 | Alert ID | `thread_checkpoints.alert_id` (+ thread, worksheet, case ID, mode) |
| 2 | Alert Type | `alerts.rule_triggered` -> `reporting.alert_categories` (config); PEP / sanctions / KYC-tier flags of network customers as secondary flags |
| 3 | Risk Score | alert risk level (fixed HIGH at intake, labelled so) and the worksheet `confidence_score` (not calibrated, labelled so) |
| 4 | Disposition Decision | AI recommendation (terminal event), final recommendation (current worksheet), human decision (`cases` / rejected worksheet) -> outcome table |
| 5 | Decision Rationale | worksheet rationale with provenance (AI-drafted, analyst-edited from the edit audit row), analyst and reviewer notes, verified citations, evidence IDs |
| 6 | Investigator Assigned | latest `investigation_assignments` row, else the `investigation_requested` audit actor; approver from the case or rejection; four-eyes warnings |
| 7 | Resolution Date | `cases.committed_at` (UTC and IST) or the rejection timestamp |
| 8 | SAR / STR filed | latest `str_filings` row (human-entered); conditional on `escalate_str` |
| 9 | Regulatory Category | the filing row's category, from `reporting.regulatory_categories` (config, unverified) |
| 10 | Audit Notes | timeline from `audit_logs`, `investigation_events`, `approval_tokens`, worksheet, case, assignments, filings, erasure; overrides; integrity line |

**Retrieval decisions (2026-12-05; details in [`retrieval.md`](retrieval.md)):**
- **Lexical arm:** our own BM25 scorer stays. A test proves it equals `rank-bm25` with Lucene IDF, so switching would only add a runtime dependency.
- **Dense arm (2026-12-05):** `all-MiniLM-L6-v2` (384-d), ingested into Qdrant and searched with HNSW in the Compose stack. It matched LSA on the benchmark but turned 4 benign dev cases into `request_info`; the owner accepted that trade-off. Since the follow-up the same day it is the only pipeline: CI, replay, evaluations and tests run it too, with embedded Qdrant (`QDRANT_URL=:memory:`) outside Compose. There is no fallback: if MiniLM, the cross-encoder or Qdrant is unavailable, the search fails instead of quietly using LSA or NumPy.

---

## 3. End-to-End Investigation & Cryptographic Approval Lifecycle

```mermaid
sequenceDiagram
    participant Analyst
    participant API as FastAPI Router + Services
    participant Graph as Compiled LangGraph (c0/rule/c1/c2)
    participant LLM as OpenRouterClient / CassetteStore
    participant MCP as FastMCP Fleet (LangChain MCP Adapters)
    participant Ver as Verifier v2 (Fail-Closed)
    participant DB as SQLite WAL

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
        API->>DB: Bump Revision -> Supersede T1 -> New Hash H2 (editor recorded as edited_by)
        API-->>Analyst: interrupt_required (H2, no token)
    end
    Analyst->>API: POST /api/v1/investigations/{thread_id}/decision/prepare (reviewer is neither requester nor last editor) -> T2 bound to H2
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
