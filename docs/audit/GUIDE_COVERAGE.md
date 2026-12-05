# Guide Coverage Matrix (Stage A, read-only, 2026-12-04)

This document checks the project against the capstone guide's requirements: commit `9b6884a`, branch `dev-mouli`, clean working tree.

**Source caveat.** `capstone_fullstack_projects.pdf` was not found on this machine (repo, `~/Downloads`, `~/Documents`, home search). The requirement wording below comes from the audit prompt, which quotes or enumerates the guide. Verify the page references against the PDF before relying on them.

**How to read it.**
- **Verdict:** `PASS` means implemented, and the evidence artefact exists and regenerates. `PARTIAL` means part of it exists. `FAIL` means it is missing.
- **Area:** the area number in `docs/audit/FULL_AUDIT.md`.
- **Role:** the guide's four team roles.
  1. Product and evaluation (Gaurav Gangrade).
  2. Knowledge, memory and tools (Chandramouli Godhandaraman).
  3. Agents and orchestration (Prasad Pawar).
  4. Control, security and deployment (Sanskriti Gupta).

**Changes since the prompt was written.** Several items in the prompt's §1 context are already out of date at `9b6884a`:
- RAG Wave 1 is committed (`5dcd907`), and Waves 2 and 3 are committed (`9b6884a`).
- MCP calls go through `langchain-mcp-adapters` (`4ee9cba`).
- Qdrant is wired in and is in Compose on port 6334.
- The 6333/6334 mismatch is fixed.
- The cross-encoder reranker is the default.

## 1. Foundational layers

| Requirement | Where | Evidence artefact | Verdict | Fix (area) | Role |
|---|---|---|---|---|---|
| Intelligence layer (agents, tools, retrieval, memory) | `src/agent/graph.py`, `src/mcp_servers/`, `src/memory/store.py` | `docs/architecture.md`, `docs/graphs/` | PASS | — | 3 |
| Evaluation layer (cases, harness, checks, judge, statistics) | `eval/run_eval.py`, `eval/metrics.py`, `eval/stats.py`, `eval/judge.py` | `docs/evaluation_report.md` (generated) | PARTIAL: no held-out LLM results, E3/E4 missing, judge kappa pending | 7, 11 | 1 |
| Deployment layer (container stack, CI, monitoring) | `docker-compose.yml`, `.github/workflows/ci.yml`, `monitoring/` | `make start`, CI `make verify` | PARTIAL: observability thin (6 panels, 3 alerts, no traces) | 6, 10 | 4 |

## 2. The three rules

| Requirement | Where | Evidence | Verdict | Fix | Role |
|---|---|---|---|---|---|
| The model proposes; code and people decide | `src/agent/disposition_guard.py`, `src/core/verifier.py`, `human_gate` in `src/agent/graph.py`, `src/api/services/approval.py` | Tests: verifier, guard, approval | PASS | — | 4 |
| Outside text is data | `src/guardrails/hooks.py:113-121,264-280` (`<untrusted_data>` envelope, deny-by-default) | `tests/test_rag_wave3.py::test_injected_passage_text_stays_inside_the_untrusted_envelope`; E2 summary | PASS | — | 4 |
| A person approves the exact change | Hash-bound single-use HMAC token, four-eyes rule | Approval tests | PASS | — | 4 |

## 3. Minimum bar

| Row | Where | Evidence | Verdict | Fix | Role |
|---|---|---|---|---|---|
| Retrieval | `src/mcp_servers/compliance_kb.py` (BM25 + LSA + RRF + MiniLM-L-6 cross-encoder + abstention), `vector_store.py` | `docs/audit/RAG_REVIEW.md`; frozen split; retrieval summary in the replay bundle | PARTIAL: the dense arm is LSA, not a learned embedding; held-out NL Recall@5 is 0.161 (stale labels); the query-side technique (`;` decomposition) is unmeasured | 1, 2, 13 | 2 |
| Tools and MCP | 4 FastMCP servers; `client.py` on `langchain-mcp-adapters` | `docs/tool_catalogue.md` (hash-checked), `tests/test_mcp_adapter_client.py` | PARTIAL: no stdio transport (guide: stdio in development) | 4 | 2 |
| Orchestration | LangGraph `StateGraph` with checkpointer and `interrupt()` | `docs/graphs/` | PASS | — | 3 |
| Memory | Short-term: checkpoints and trimming (`src/memory/store.py:46,79`). Long-term: custom `LongTermMemoryStore` | `docs/memory_policy.md` | PARTIAL: not a LangGraph `BaseStore`; evaluation runs see empty long-term memory | 5, 9 | 2 |
| Planning | Plan node, bounded replanning (`replan_graph`, `max_replans`) | E4 `no_replanning` arm (configured) | PARTIAL: E4 has no results | 7 | 3 |
| Multi-agent | C2 supervisor + 4 specialists (`src/agent/c2_stages.py`) | E1 smoke (C2 0.70 on v3, 0.60 on v2) | PARTIAL: no held-out C2 result | 7 | 3 |
| Improvement | Reflexion loop + frozen playbook (`src/reflexion/`, `config/reflexion_playbook.json`) | Playbook `frozen_by` says "scripted approval, no human reviewer" | FAIL until a person reviews the 2 lessons; E3 has no results | 7, 13 | 3 |
| Evaluation and monitoring | Harness and metrics; Prometheus, Grafana and Loki | Report; 1 dashboard (6 panels); 3 alerts | PARTIAL | 6, 7, 11 | 1, 4 |
| Human control and hooks | `pre_tool_hook` / `post_tool_hook`, `human_gate`, four-eyes approval | Hook and approval tests | PASS | — | 4 |
| Security | RBAC, injection rules, PII masking, envelope, tipping-off guard, verifier | E2: 132 attacks, ASR 87.9% → 2.3%, false blocks 0/320 | PARTIAL: rules only (no classifier guard such as Prompt Guard or Llama Guard); E2's `defenses_off` disables only the post-tool hook | 7 | 4 |
| Deployment | Compose (11 services incl. Qdrant), `make start`, CI | `docker compose config`; image built 2026-12-04 | PASS. Note: Prometheus scrapes `host.docker.internal`, not `api:8000` | 6 | 4 |

## 4. Common stack

| Row | Guide default (per prompt) | AuditGuard | Verdict | Fix |
|---|---|---|---|---|
| Models | Open or hosted LLM | `openai/gpt-5-mini` via OpenRouter, all agent roles (local Qwen until 2026-12-05) | PASS | — |
| Judge | Different family, calibrated | `google/gemini-3.1-flash-lite` (cross-family; local gemma-4-e2b until 2026-12-05), blinded, position-swap test | PARTIAL: kappa pending (human labels) | 13 |
| Orchestration | LangGraph | LangGraph | PASS | — |
| Tools | FastMCP + `langchain-mcp-adapters`; stdio in dev, HTTP in Docker | Adapters for in-process and HTTP | PARTIAL: no stdio | 4 |
| Retrieval | BM25 + learned embeddings in a vector store + reranker | BM25 + LSA in Qdrant/NumPy + cross-encoder | PARTIAL: no learned embedding (Wave 1: none beat LSA) | 2 |
| Guardrails | Layered guards | Rules, envelope, verifier, RBAC | PARTIAL: no model-based guard | 7 (E2 per-layer arms) |
| Improvement | Reflexion with a human-approved playbook | Playbook approved by script | FAIL until a human review | 13 |
| Evaluation | One harness, configs per arm, code checks before the judge | `eval/run_eval.py`, `config/experiments/*.yaml` | PARTIAL: failed/timed-out runs not reported as a metric; offline fallback not counted as an error | 7, 11 |
| Observability | Metrics, logs, traces | Prometheus + Loki; no traces (`langfuse` is in an optional extra but not wired) | FAIL for traces | 10 |
| Serving | API + UI | FastAPI + workbench + Chainlit | PASS | — |

## 5. Evaluation protocol

| Requirement | Evidence | Verdict | Fix |
|---|---|---|---|
| 60+ cases written before running | golden_v3_sg: 320 (96 dev / 192 held-out / 32 challenge); golden_v2: 280 + 120 `fresh_holdout` | PASS | — |
| ~20 dev / ≥40 held-out, variants kept together, held-out unreadable | Physical separation (`eval/golden_*/held_out`), loader-isolation tests | PASS, with disclosures (below) | 7 |
| Checks done with code first | Verifier v2, metrics, then the judge | PASS | — |
| Judge calibrated on ≥20 human labels with Cohen's kappa | `eval/calibration.py`; annotator CSVs in `eval/human_labels/` | FAIL: no labels yet (human) | 13 |
| One harness, config per arm | `eval/run_eval.py`, E1–E4 YAML; retrieval arms in `config/experiments/retrieval/` | PASS | — |
| E1–E4 as defined | Configs exist | PARTIAL: E1 has deterministic held-out plus a 10-case LLM smoke; E2 done; E3 and E4 have no results | 7 |
| Per configuration: task success, policy violations, attack success, false blocks, cost/case, p50 and p95 latency, errors incl. failed and timed-out runs | `eval/metrics.py:421` has p50/p95; accuracy, cost, tool error rate | PARTIAL: no failed/timed-out run count, no policy-violation count in E1 | 7, 11 |
| Final held-out comparison ×3 with spread | E1/E3/E4 YAML have `repeats: 3` | FAIL: never run with LLM modes | 7 |

**Disclosures required.**
- **golden_v2 held-out and challenge were tuned on** (amendment 2026-11-30).
- **golden_v3_sg: root KYC alone separates the labels.** This is not disclosed in the submission report, which cites only the golden_v2 anti-shortcut baselines.
- **`fresh_holdout` has been seen.** A 30-case live C1 result on it was viewed on 2026-12-01, and the C1 prompt changed afterwards (2.2.0 → 2.4.0). By the guide's rule, those 30 cases are now development cases; only the other 90 are untouched.
- **golden_v3 held-out is observed on every CI run.** The zero-drift gate runs the deterministic modes on all 192 cases each time. Retrieval defaults then changed (Wave 2, chosen on the retrieval tune split and on dev, not on held-out).
- **No preregistration amendment** yet covers the 2026-12-04 retrieval defaults, `as_of_date` or the MCP-client migration.

## 6. Prompts, tokens and sampling

| Requirement | Evidence | Verdict | Fix |
|---|---|---|---|
| Six-slot prompts in versioned files | `config/prompts/` has C1, the C2 supervisor, specialist and reporter, and the retrieval query arms | PARTIAL: inline prompts remain in `src/agent/llm_client.py:43` (narrative), `src/agent/reasoning.py:24` (`SYSTEM_RULES`), `src/reflexion/loop.py:262` (reflector) and `eval/judge_prompts.py` (judge, versioned in code) | 3 |
| Tokens and sampling set deliberately | Per-role temperature, `max_tokens` and seed in `config/models.yaml` | PARTIAL: no measurement of the token share per context part or of truncations | 3 |
| Stale wording | `config/prompts/c1_investigator.yaml:8` says "top-3 relevant frozen lessons", but `lesson_retrieval.top_k: 2` | FAIL (small) | 3 |

## 7. Team

| Requirement | Evidence | Verdict | Fix |
|---|---|---|---|
| Four roles | `docs/CONTRIBUTIONS.md` role table | PARTIAL: names are `[TEAM]` | 13 |
| Two separations (tuner writes no held-out cases; defence builder writes no attacks) | Checklist in `docs/CONTRIBUTIONS.md:16-18` | FAIL until people fill and sign it | 13 |
| Contribution log | `docs/CONTRIBUTIONS.md` | PARTIAL: unsigned | 13 |

## 8. Submission

| Item | Evidence | Verdict | Fix |
|---|---|---|---|
| README: one-command start | `README.md:31` (`make start`) | PASS | — |
| Redrawn diagram and numbered walkthrough | `docs/architecture.md`, `docs/submission/architecture_walkthrough.md` | PASS | — |
| Threat model, memory policy | `docs/threat_model.md`, `docs/memory_policy.md` | PASS | 5 (memory policy changes with the store) |
| Evaluation report (4–6 pages) | `docs/submission/evaluation_report_final.md` | PARTIAL: still cites `gpt-5-mini`, Postgres and old results; numbers are partly hand-typed | 12 |
| Experiment log | `docs/experiment_log.md` (generated) + curated log | PARTIAL: generated log polluted by about 47 test-suite runs | 11 |
| Contribution log | see §7 | PARTIAL | 13 |
| Slides and backup demo recording | `docs/submission/demo_script.md` only; no slides or recording in the repo | FAIL (human) | 13 |
| No keys or private data in the repo | `.env` gitignored | PARTIAL: **`.env-old` is tracked and holds 8 secret-like values** | — (remove and rotate; human decision) |

## 9. Final-evaluation evidence

| Criterion | Evidence | Verdict |
|---|---|---|
| Scope and impact: real user, measured outcome, honest limits | Report §1 and §10 | PARTIAL: the limits need the v3 shortcut and held-out NL disclosures |
| Technical depth: minimum bar, both signature challenges, fair experiments | §3; E4 maps the challenges but has no results; E1 fairness not enforced in code | PARTIAL |
| Presentation: one request traced; numbers with context | Viva Q1 answer; no trace tool | PARTIAL (area 10) |
| Viva questions 1–8 (`docs/submission/viva_prep.md`) | Q1 trace → walkthrough (PARTIAL, no trace UI); Q2 model vs code → threat model (PASS); Q3 single-agent baseline → E1 (PARTIAL, smoke only); Q4 experiment that changed the design → curated log (PASS); Q5 traces for missing evidence, failed tool and injection → transcripts and logs (PARTIAL, no traces); Q6 memory → memory policy (PASS); Q7 lessons → E3 (FAIL, no results, lessons not human-reviewed); Q8 pilot → viva prep (PASS) | PARTIAL |
