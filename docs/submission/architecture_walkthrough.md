# AuditGuard — Numbered Walkthrough of One Request

This walkthrough follows one alert through the architecture in [`docs/architecture.md`](../architecture.md), in C2 (multi-agent) mode. Node names come from the compiled graph [`docs/graphs/llm_c2.mmd`](../graphs/llm_c2.mmd). In the viva, each person should be able to redraw this flow and explain the steps they own.

**Principle:** the detector proposes, the agent investigates, the evidence supports, the human decides.

## The path at a glance

```
Analyst → Workbench UI → FastAPI (auth, rate limit, input guardrails)
  → LangGraph C2: supervisor_plan → flow_tracer → parallel_specialists
      → hypothesis_evaluation → supervisor_replan_check
          ├─ replan:    flow_replan → post_replan_kyc → hypothesis_evaluation (loop, ≤ max_replans)
          └─ no replan: reporter_critic → human_gate (interrupt) → commit_disposition → END
  every tool call: pre-tool hook → FastMCP server → post-tool hook
  alongside: checkpoints, audit log, traces, Prometheus metrics, Loki logs
```

## Steps

| # | Box | What happens | Who decides | Code |
|---|---|---|---|---|
| 1 | **Workbench UI** | The analyst signs in (`POST /api/v1/auth/token`, PBKDF2 password check, HS256 JWT with `sub`, `role`, `jti`). They pick an alert and mode `c2_multi`, then open the SSE stream. | Person | `src/ui/static/js/`, `src/api/users.py` |
| 2 | **FastAPI gateway** | Checks the JWT and role and applies the rate limit (429 on breach). Runs input guardrails on the request (422 on injection). Loads the alert from `bank-records`; an unknown ID returns 404, with no invented fallback. Registers the thread and starts the run. One `X-Correlation-ID` follows the run from here. | Code | `src/api/routes/investigations.py`, `src/api/auth.py`, `src/api/ratelimit.py`, `src/observability/correlation.py` |
| 3 | **`supervisor_plan`** | The supervisor LLM proposes an investigation plan inside the bounds of `PolicyConfig` (window ≤ 30 days, hops ≤ 5). It writes typed hand-offs to the four specialists, adds up to 3 prior human-approved episodes for the same root customer (marked as possibly stale, wrapped as untrusted data), and reserves budget for the critic. | Model proposes; code bounds it | `src/agent/c2_stages.py`, `src/core/policy.py`, `src/memory/subject_history.py` |
| 4 | **Hooks around every tool call** | **Pre-tool:** the per-agent RBAC allow-list, the policy bounds and the shared `BudgetLedger` (15 tool calls, $0.15, 3 replans, 2 critique retries). **Post-tool:** PII masking, injection screening, and one XML-escaped `<untrusted_data source="tool:…">` envelope around every result, plus an audit-log entry. | Code | `src/guardrails/hooks.py`, `src/guardrails/guardrails.py` |
| 5 | **`flow_tracer`** | Reads the alert context and transactions from `bank-records` (read-only, row cap, 5 s deadline). Asks `graph-engine` for candidate fund flows: a `MultiDiGraph` with `Decimal` maths and deterministic `PATH-*` / `CALC-*` IDs. | Model chooses tools; code computes | `src/mcp_servers/bank_records.py`, `src/mcp_servers/graph_engine.py`, `src/core/graph_math.py` |
| 6 | **`parallel_specialists`** | Two specialists run at the same time. `benign_investigator` checks KYC, the commercial registry and 365-day counterparty history. `regulatory_analyst` searches `compliance-kb` (BM25 + dense + RRF + reranker, with abstention). Each returns supporting and contradicting evidence IDs. | Model | `src/agent/c2_loop.py`, `src/mcp_servers/compliance_kb.py`, `src/core/corroboration.py` |
| 7 | **`hypothesis_evaluation`** | Scores the competing hypotheses (suspicious vs benign) against the evidence registry. Records contradictions and missing evidence. | Model proposes; scoring rules cap it | `src/agent/hypothesis_eval.py`, `src/core/scoring.py` |
| 8 | **`supervisor_replan_check`** | If the evidence contradicts the plan (for example, scatter legs with no consolidation inside the window), it proposes new bounds and routes to `flow_replan`. Replans are counted on the supervisor side, so the loop always ends at `max_replans`. | Model proposes; code counts and caps | `src/agent/c2_routing.py`, `src/agent/replanning.py` |
| 9 | **`flow_replan` → `post_replan_kyc`** | Re-runs the graph scan with the new bounds and writes a `ReplanRecord` comparing before and after. Fetches KYC for accounts the replan newly found, then returns to step 7. | Code (bounded) | `src/agent/replanning.py`, `src/agent/graph.py` |
| 10 | **`reporter_critic`** | Drafts the worksheet. Verifier v2 runs fail-closed checks: every INR figure recomputed in `Decimal` (≤ ₹0.01), every cited ID present in this run's registry and relevant, no guilt or tipping-off language. A failure feeds structured discrepancies back for up to 2 repairs; still failing → `request_info`. `case-actions.draft_disposition_report` stores the draft idempotently per `(thread_id, revision)`. | Code checks; model repairs | `src/core/verifier.py`, `src/agent/critique.py`, `src/mcp_servers/case_actions.py` |
| 11 | **`human_gate` (`interrupt()`)** | The graph pauses. The reviewer sees the exact worksheet and its canonical SHA-256 hash. **Approve:** a single-use HMAC token bound to that hash. **Edit:** restricted fields only; re-verified, new hash, old token invalid, and a different reviewer must approve. **Reject:** recorded, nothing filed. The requester and the last editor can never approve (`403 SELF_APPROVAL_FORBIDDEN`). | **Person** | `src/api/services/approval.py`, `src/db/case_repo.py` |
| 12 | **`commit_disposition`** | `case-actions.submit_case_disposition` checks there is an active interrupt, consumes the token atomically (exactly one winner, so a replay gets 409), writes the case and audit rows, then saves the human-approved episode to long-term memory. `Command(resume=…)` ends the graph. | Code, after the person | `src/mcp_servers/case_actions.py`, `src/memory/store.py` |
| 13 | **Reply and observability** | SSE events mirror the real node transitions. Every LLM call is logged with model, tokens, cost, latency and prompt version. Prometheus counts tool calls, citations and latency, and Grafana alerts on repeated MCP failures. Checkpoints allow resume after a crash. | Code | `src/llm/client.py`, `src/observability/`, `monitoring/` |

## What changes in the other modes

- **C0 (`c0_fixed`):** `gather_evidence → draft → human_gate`. A fixed 30-day / 4-hop scan (`config/models.yaml` `c0_fixed`; 14 days before the 2026-11-30 tuning), no LLM, no replans. It is the baseline for E1.
- **`rule_engine`:** deterministic bounded replanning and corroboration with no LLM. It is the strong code-only reference.
- **C1 (`c1_single`):** one ReAct agent (`agent_loop`) holds all the read tools, then `hypothesis_evaluation → human_gate`. Same tools and budget as C2.

## The three rules, as they appear in this flow

1. **The model proposes, code and people decide.** Steps 5, 10 and 12 put money, IDs and permissions in code. Step 11 is a person.
2. **Outside text is data.** Steps 3 and 4 wrap memory and every tool result as `<untrusted_data>`.
3. **A person approves the exact change.** Step 11 ties the token to the hash, and any edit invalidates it.
