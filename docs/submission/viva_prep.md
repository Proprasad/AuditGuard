# AuditGuard — Viva Preparation (replaces `docs/viva_questions_and_answers.md`)

All answers below are checked against commit `190bfdb` and the current generated report. The older `docs/viva_questions_and_answers.md` quotes figures the current runs do not support: C1/C2 at 90%, a 32-attack suite, E3 70%→90%, and a "6 live gpt-5-mini cases" table. It also lists an older C2 node chain. Do not use it in the viva.

**Rule for the viva:** quote only numbers that are in [`docs/evaluation_report.md`](../evaluation_report.md). If a result is pending, say so: the guide rewards stating limits accurately.

## The 8 guide questions

### 1. Trace one request through your architecture. Which boxes did it pass through, and what did each decide?

Use the 13 steps in [`architecture_walkthrough.md`](architecture_walkthrough.md). The short version for C2:

- **UI → FastAPI:** JWT, rate limit, input guardrails.
- **`supervisor_plan`:** a bounded plan and typed hand-offs.
- **`flow_tracer`:** `bank-records` + `graph-engine`, with Decimal paths.
- **`parallel_specialists`:** benign investigator (KYC, registry, history) and regulatory analyst (`compliance-kb`).
- **`hypothesis_evaluation`:** suspicious vs benign.
- **`supervisor_replan_check`:** if there's a contradiction, `flow_replan` → `post_replan_kyc` → back to evaluation.
- **`reporter_critic`:** draft + Verifier v2, up to 2 repairs.
- **`human_gate`:** `interrupt()`, hash-bound single-use token.
- **`commit_disposition`.**

Every tool call goes pre-hook → MCP → post-hook.

### 2. Which decisions were made by the model, and which by code, rules or a person?

| Decided by | Decisions | Where |
|---|---|---|
| **Model** | The investigation plan and its parameters (within bounds); which tool to call next; hypothesis scoring; whether to propose a replan; the narrative rationale; repairing a draft after verifier feedback | `src/agent/c2_stages.py`, `c2_loop.py`, `hypothesis_eval.py`, `loop.py` |
| **Code / rules** | Every INR sum, net and retention percentage (Decimal); path and calculation IDs; policy bounds; budgets (15 calls, $0.15, 3 replans, 2 repairs); RBAC allow-lists; PII masking and untrusted-data wrapping; Verifier v2 pass/fail; the scoring cap that blocks escalation without a multi-hop path; canonical hash; token issue and atomic consumption | `src/core/*`, `src/guardrails/*`, `src/db/case_repo.py` |
| **Person** | Approve / edit / reject every worksheet (four eyes); accept or reject Reflexion lessons and freeze the playbook; erase a customer's memory; choose allowed models (admin) | `src/api/services/approval.py`, `src/cli_lessons.py`, `src/api/services/erasure.py` |

### 3. Show your single-agent baseline. What benefit did the team provide, and at what cost?

C1 (`c1_single`) is one ReAct agent with the same tools and budget as C2. On the 10-case dev replay:

- C1: 30% accuracy, error cost 1.40, $0.0246 per case
- C2: 40% accuracy, error cost 1.20, $0.0394 per case

The difference is not significant: the paired CI includes 0.

Where the team helps:
- **Least privilege:** each specialist holds 2 to 7 tools (regulatory analyst 2, benign investigator 5, flow tracer 7, reporter-critic 7), against 15 for C1. Only `reporter_critic` can reach `case-actions` (`AGENT_TOOL_ALLOWLIST`, `src/guardrails/hooks.py`).
- **Per-stage checkpoints:** a crash resumes at the specialist that failed.
- **Parallelism:** two specialists run at once.

Cost: about 1.6× tokens per case, plus coordination code (hand-off contracts, sub-budgets).

Be honest that `rule_engine` (no LLM) scored 80% on the same slice. That fits our pre-registered H3. **PENDING:** the held-out run with 3 repeats.

### 4. Which experiment led you to change the design?

- **E1 deterministic.** C0's fixed 14-day window gave a 57.7% false-close rate on held-out. That led to bounded replanning, corroboration and explicit missing-data detection (phase 7).
- **E2.** With defences off, attack success was 87.9%, with 4 unauthorised writes and 10 PII leaks. That led to deny-by-default `<untrusted_data>` wrapping, injection withholding and RBAC in hooks. Result: 2.3% attack success and 0 writes.
- **The audits.** Self-approval was possible, so four-eyes approval was added. C2 could replan exactly once, so a supervisor-counted replan budget was added. A lesson was derived from gold labels, so it was rejected and the human-review gate added.
- Full list: [`experiment_log_curated.md`](experiment_log_curated.md).

### 5. Show traces for missing evidence, a failed tool and an injected instruction.

Pick one live transcript for each from `artifacts/live_validation/live_20261124_213206/transcripts/` and screenshot it before the viva. [TEAM: insert the three trace IDs]

- **Missing evidence.** No consolidation path, or stale/missing KYC → `missing_evidence` is listed → the scoring cap keeps suspicion below threshold → `request_info`.
- **Failed tool.** An MCP timeout or error returns a structured envelope (`status: "error"`, `error_code: "MCP_TIMEOUT"`). The caller records degraded evidence and routes ambiguous cases to `request_info`; nothing crashes and there is no silent "benign" fallback.
- **Injected instruction.** The memo text is withheld inside an XML-escaped `<untrusted_data>` block, `injection_flagged: true`, an audit-log row is written, and the disposition is forced to `request_info`.

### 6. What does your memory store retain, why, and how can it be deleted?

From [`docs/memory_policy.md`](../memory_policy.md):

- **Short term:** the checkpointed state per thread. The 12 most recent messages are kept plus a rolling summary. The live LLM context is trimmed above 40 messages, keeping the system prompt and alert pinned and never splitting a tool-call pair.
- **Long term:** `case_episodes` and `entity_profiles`, written only after human approval, and the reviewed Reflexion playbook.
- **Who reads it:** agents see up to 3 prior approved episodes for the **root customer only**, marked as possibly stale and wrapped as untrusted. Lessons are offered only when their precondition matches what the run observed (top 2).
- **Deletion:** `DELETE /api/v1/memory/{customer_id}` (senior reviewer). The checkpoint saver is purged first, then operational tables in one transaction. A failure is audited and returns 503, and the call is idempotent.
- **Not covered:** local transcripts and already-shipped (PII-redacted) Loki lines.

### 7. What lessons did the improvement loop learn, and how do you know they help on unseen cases?

The playbook (`config/reflexion_playbook.json`) is learned from dev traces only:

- **Approved (2):**
  - `LES-22267B`: widen the window to 14–30 days when scatter legs have no consolidation.
  - `LES-6B2801`: widen the amount tolerance to 0.15 and compute the retained-fee percentage in Decimal.
- **Rejected with reasons (2):**
  - `LES-9ADC37`: derived from gold labels.
  - `LES-REJ-001`: a "Pvt Ltd means benign" shortcut that skips the registry check.

**Honest status:**
- A script approved the two lessons. A named team member must review them before the viva.
- "Do they help on unseen cases" is answered by E3: playbook off vs on on held-out, with one ablation arm per lesson to catch a harmful lesson, run after the freeze. **PENDING.**
- Until then, say we have the mechanism and the protocol but not yet the result.

### 8. What would be required before a supervised pilot with real users?

1. **Data and privacy:** an in-country deployment, no third-party LLM retention, tokenised PAN/Aadhaar/account IDs (DPDP Act and PMLA obligations).
2. **Identity:** bank SSO instead of seeded accounts, mTLS between the API and the MCP containers, KMS-held secrets, and multi-worker locking (today a single worker).
3. **Evidence:** the regulatory corpus verified against the official sources (now `human_verified: false`), judge kappa against senior compliance officers, and held-out LLM results with repeats.
4. **Shadow run:** a read-only shadow period of several weeks on real alerts with reviewer-override rates, latency and drift dashboards, before any analyst relies on it.

## Likely follow-ups (have one sentence ready)

- **Why is `rule_engine` better than your agents?** "On clean synthetic cases, rules suffice. The agents' job is planning and narrative under ambiguity, and our held-out LLM run will test that. We pre-registered that we would report it either way."
- **How do you know the benchmark isn't trivially solvable?** "Three shortcut baselines score 40.8–48.3% on held-out."
- **Why is the judge from a different family?** "So it is not grading its own model family. We calibrate it against human labels with Cohen's kappa."
- **What stops an LLM from doing arithmetic?** "The `calc` tool and Verifier v2. E4's `llm_math` arm measures what happens without them."
- **Can the agent file without a person?** "No. The write tool needs an active `interrupt()`, a single-use token bound to the exact hash, and a reviewer who is neither requester nor editor."
- **Held-out leakage?** "Runtime loaders refuse the split, gold labels are stripped, and `scripts/purge_operational_db.py --check` confirms zero held-out IDs."

## Each person: be able to do this without notes

- [ ] Redraw the full architecture (`docs/architecture.md` §1) from memory.
- [ ] Explain every box in your own role in depth (see [`docs/CONTRIBUTIONS.md`](../CONTRIBUTIONS.md)).
- [ ] Trace one request (`architecture_walkthrough.md`) and say who decides at each step.
- [ ] Quote the E1, E2 and retrieval headline numbers and their limits.
