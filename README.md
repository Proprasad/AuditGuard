# AuditGuard v3: Evidence-Grounded AI Investigation System for Ambiguous Fund-Flow Networks

> **Primary Architectural Principle:** *The detector proposes. The agent investigates. The evidence supports. The human decides.*

AuditGuard v3 is an agentic Anti-Money Laundering (AML) investigation and decision-support system for ambiguous Indian scatter-gather fund-flow networks. It pairs **real tool-calling LLM agent loops (`C1` ReAct & `C2` Supervisor + 4 RBAC Specialists)** and **fair deterministic baselines (`C0` Fixed & `rule_engine`)** inside compiled **LangGraph `StateGraph` workflows with native `interrupt()` human gating**, **`nx.MultiDiGraph` + exact `decimal.Decimal` fund-flow & deduplicated aggregate-root conservation math**, **4 least-privilege FastMCP servers (called through `langchain-mcp-adapters`)**, **Retrieval v2 (167 passages: BM25 + `all-MiniLM-L6-v2` vectors in Qdrant + RRF + a MiniLM cross-encoder that also decides abstention)**, **Verifier v2 (6 fail-closed deterministic checks)**, and **single-use HMAC-SHA256 disposition commits**.

---

## Quick Local Setup & Startup

```powershell
# 1. Copy template and generate strong random local secrets + seeded user passwords
Copy-Item .env.example .env
python scripts/init_env.py

# 2. Launch FastAPI + Analyst Workbench (sign in with ANALYST_PASSWORD / REVIEWER_PASSWORD / ADMIN_PASSWORD from .env)
.\scripts\start_local.ps1
```

- **Compliance Analyst Web Workbench:** `http://127.0.0.1:8000/`
- **Swagger OpenAPI Docs:** `http://127.0.0.1:8000/api/docs`
- **Health & Prometheus Metrics:** `http://127.0.0.1:8000/health` | `http://127.0.0.1:8000/metrics`
- **Grafana (with `make start`):** fleet overview `http://127.0.0.1:3001/d/auditguard-aml-main` | one case `http://127.0.0.1:3001/d/auditguard-case` (see `docs/monitoring.md`)
- **Prometheus and alerts (with `make start`):** `http://127.0.0.1:9090/alerts`
- **Optional Chainlit chat UI:** `chainlit run src/ui/app.py --port 8001`. Each person signs in with their own account (`analyst` / `reviewer` / `admin`); it needs `CHAINLIT_AUTH_SECRET`, which `python scripts/init_env.py` adds to an existing `.env`.
- **Four-eyes approval:** the user who started an investigation, and whoever last edited its worksheet, can never approve it (`403 SELF_APPROVAL_FORBIDDEN`). Start as `analyst`, approve as `reviewer` or `admin`.
- **Log out:** the workbench's top-bar log-out button revokes the session token server-side and closes any live stream. Chainlit's user-menu logout revokes its API token too.

### One-command start / stop (macOS / Linux)

```bash
python scripts/init_env.py           # once: adds any missing secrets to .env (never overwrites)
make start                           # full Docker Compose stack (project "auditguard-v3"); waits until healthy
make stop                            # stop it (data volumes kept; scripts/stop.sh --volumes deletes them)
make start-local / make stop-local   # API + workbench only, from the local venv (PORT=8000 by default)
```

- **Ports:** all Compose ports are published on `127.0.0.1` only. `make start` checks them first; a busy port stops the start with a clear message.
- **Database:** SQLite only. Locally it is `data/auditguard.db` (LangGraph checkpoints in `data/auditguard.langgraph.sqlite`). In Compose the API, bank-records and case-actions containers share one SQLite file on the `auditguard_db` volume: bank-records opens it read-only (`mode=ro` + `PRAGMA query_only`) and case-actions through a table-scoped writer (SQLite authorizer: writes only to worksheets, approval_tokens, cases and audit_logs, no DDL).
- **Single worker:** run the API single-worker (the default). Runs execute in-process, so any thread still `running` at start-up is marked `interrupted`; continue it with `POST /api/v1/investigations/{thread_id}/resume`.

---

## Execution Modes & Evaluation Infrastructure

| Mode | Type | Description |
|---|---|---|
| `c0_fixed` | Deterministic | Fixed 30d / 4-hop scan (`config/models.yaml` `c0_fixed`), root + 3 counterparty KYC/registry, `compute_flow_conservation`, 3-way decision rule, 0 replans, 0 LLM calls. |
| `rule_engine` | Deterministic | Bounded replanning + proactive 365d counterparty history corroboration (`src/core/corroboration.py`) + explicit missing-data detection + evidence-weighted rubric (`allow_llm=False`). |
| `c1_single` | Live / Replay LLM | Versioned 6-slot prompt (`config/prompts/c1_investigator.yaml` v2.5.0), async OpenRouter tool-calling loop (`calc`, `replan_graph`, `finish`, MCP tools), Verifier v2 repair retries, transcript logging (`runs/<run_id>/transcripts.jsonl`). |
| `c2_multi` | Live / Replay LLM | Supervisor planning/replan + 4 RBAC-scoped specialists (`flow_tracer`, `benign_investigator`, `regulatory_analyst`, `reporter_critic`) with per-handoff sub-budgets. |

- **Benchmark Datasets:** Primary `golden_v3_sg` (`320` scatter-gather cases built from Kaggle IBM AMLworld SCATTER-GATHER attempts, INR with foreign-currency SWIFT legs and Indian bank names: `96` dev under `data/golden_v3_sg/dev/`, `192` held-out under `eval/golden_v3_sg/held_out/`, `32` challenge under `eval/golden_v3_sg/challenge/`; imported from the handover workbooks by `python -m data.generator_v3.import_xlsx`), legacy parametric `golden_v2` (`60` dev / `120` held-out / `30` challenge plus `fresh_holdout`, selected with the `v2_*` split names), `red_team_v2` (`132` attacks + `320` benign memos), and Retrieval Benchmark v2 (`110` queries with `20%` unanswerable).
- **LLM Execution Modes:** `--llm live | record | replay | offline` via `src/llm/client.py` and `src/llm/replay.py`.
- **Quality Judge:** `eval/judge.py` (cross-family: `google/gemini-3.1-flash-lite` judging the `openai/gpt-5-mini` agents, both via OpenRouter, `temperature=0`, blinded worksheets, G1–G7 rubric, position-swap bias test, calibration CLI in `eval/calibration.py`).

---

## Verification, Keyless Replay & Evaluation Commands

```powershell
# Full CI verification gate (ruff, mypy --strict, full pytest suite, offline smoke replay & held-out zero-drift gates)
make verify

# Keyless offline reproduction of E1 smoke replay, E1 192+32 deterministic held-out, E2 red-team v2,
# Retrieval v2 benchmark, and automatic regeneration of docs/evaluation_report.md from JSON summaries
make replay

# Regenerate docs/evaluation_report.md from JSON summaries + print 4-pipeline retrieval benchmark report
make report
python -m src.cli retrieval-bench --report

# Run pre-registered experiments (YAML honours split, repeats, modes, budgets, and metrics).
# Live runs stop at a spending cap (default $3, --max-run-cost-usd) and continue with --run-id <id> --resume.
python -m eval.run_eval --config E1
python -m eval.run_eval --config E2
python -m eval.run_eval --config E3
python -m eval.run_eval --config E4

# CI accuracy floor: offline dev split; fails if rule_engine, C1 or C2 drops below 45%
make eval-gate

# Human review of Reflexion lessons, then freeze (records sha256; edited frozen playbooks are refused)
python -m src.cli lessons list --status pending
python -m src.cli lessons accept LES-XXXX --reviewer "<you>" --reason "<why it generalises>"
python -m src.cli lessons freeze --reviewer "<you>"

# MCP tool catalogue (docs/tool_catalogue.md is generated; a test fails if it is stale)
make catalogue

# AML Investigation Disposition Reports (read-only; confidential: keep the output out of git, runs/ is ignored)
python -m src.cli reports export --all --format html --out runs/reports   # or --thread <id>, --format json|csv
make reports

# Single-alert CLI investigation (supports --llm live|record|replay|offline and --cassette)
python -m src.cli investigate ALT-2026-0412 --mode c1_single --llm replay --cassette eval/cassettes/e1_smoke_10.jsonl

# Check operational DB has 0 held-out leakage
python scripts/purge_operational_db.py --check
```

---

## Key Documentation

- **[Submission index (what the guide asks for, and where it is)](docs/submission/00_SUBMISSION_INDEX.md)**
- **[Evaluation report (narrative)](docs/submission/evaluation_report_final.md)**
- **[Reproducible Evaluation Report (auto-generated from `summary.json`)](docs/evaluation_report.md)**
- **[Pre-Registered Experimental Protocol (E1–E4)](docs/preregistration.md)**
- **[System, Component, Data-Flow & Database Architecture](docs/architecture.md)**
- **[STRIDE Threat Model & Residual Risks](docs/threat_model.md)**
- **[Memory Retention & Deletion Policy](docs/memory_policy.md)**
- **[Retrieval: pipeline, evaluation and decisions](docs/retrieval.md)**
- **[AML Investigation Disposition Report](docs/disposition_report.md)**
- **[Monitoring](docs/monitoring.md)** and **[Tracing](docs/tracing.md)**
- **[Team, roles and contribution log](docs/CONTRIBUTIONS.md)**
- **[Regulatory Corpus v2 `[HUMAN]` Verification Checklist](data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md)**
- **[In-Depth Setup & Execution Guide](docs/IMPLEMENTATION_GUIDE.md)**

---

## Limitations

1. **Synthetic Evaluation Data:** `golden_v3_sg` maps public Kaggle IBM AMLworld scatter-gather attempts onto synthetic Indian KYC, banks and fixed illustrative FX rates; `golden_v2` and `red_team_v2` are parametrically generated. None of it is real bank customer data. In `golden_v3_sg` the root account's KYC (registration, risk rating) alone separates `escalate_str` from `close_benign`, so its accuracies overstate task difficulty. Performance on live institutional payment rails has not been measured.
2. **Pending `[HUMAN]` Labeling & Statutory Verification:**
   - Independent human adjudication templates for 40 ambiguous dev cases (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and 60 blinded worksheets (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) remain empty awaiting human compliance annotators; judge–human Cohen's kappa is reported as `awaiting_human_annotations` until populated.
   - Regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` until verified against official Gazette of India / RBI / FIU-IND / FATF originals ([HUMAN_VERIFICATION_CHECKLIST.md](data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md)).
3. **Keyless Replay Scope:** `make replay` reproduces the recorded 10-case dev LLM cassettes (`eval/cassettes/e1_smoke_v3_10.jsonl`, legacy `e1_smoke_10.jsonl`) plus the full deterministic held-out, E2 red-team v2 and Retrieval v2 suites without API keys. The live held-out E1 run (all four modes, 1 repeat) is kept as recorded (`eval/replay_bundle/e1_held_out_live_summary.json`); repeating it needs a funded OpenRouter key. E3 and E4 were not run.
4. **Held-Out Result:** on the 192 held-out cases the deterministic modes (C0 99.5%, rule engine 93.8%) beat both LLM modes (C1 81.2%, C2 74.0%); no mode closed a case that should have been escalated. See the [evaluation report](docs/submission/evaluation_report_final.md).
5. **Retrieval Models:** the MiniLM bi-encoder and cross-encoder are downloaded on first use (CPU torch); there is no fallback if they or Qdrant are unavailable.
6. **India-only jurisdiction:** money fields are INR-typed and the corpus is Indian; a US SAR profile is a proposed design, not implemented ([ADR 0001](docs/adr/0001-us-sar-jurisdiction-profile.md)).
7. **Decision-Support Only:** AuditGuard never files STRs autonomously, never freezes accounts, and prohibits criminal guilt assertions; every committed disposition requires an authenticated human reviewer signature and matching canonical SHA-256 payload hash.
