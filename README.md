# AuditGuard v3: Evidence-Grounded AI Investigation System for Ambiguous Fund-Flow Networks

> **Primary Architectural Principle:** *The detector proposes. The agent investigates. The evidence supports. The human decides.*

AuditGuard v3 is an agentic Anti-Money Laundering (AML) investigation and decision-support system for ambiguous Indian scatter-gather fund-flow networks. It pairs **real tool-calling LLM agent loops (`C1` ReAct & `C2` Supervisor + 4 RBAC Specialists)** and **fair deterministic baselines (`C0` Fixed & `rule_engine`)** inside compiled **LangGraph `StateGraph` workflows with native `interrupt()` human gating**, **`nx.MultiDiGraph` + exact `decimal.Decimal` fund-flow & deduplicated aggregate-root conservation math**, **4 least-privilege FastMCP servers (`fastmcp.Client`)**, **Retrieval v2 (167 verifiable passages, BM25 + Dense SVD + RRF + Reranker with calibrated abstention)**, **Verifier v2 (6 fail-closed deterministic checks)**, and **single-use HMAC-SHA256 disposition commits**.

---

## One-Command Full-Stack & Local Startup

### Option A — Full Container Fleet (`docker compose` — One Command, macOS / Linux / Windows)
```bash
make up
# Auto-initializes .env secrets if absent and starts PostgreSQL 16, Qdrant Vector Store (:6333),
# 4 HTTP FastMCP Servers (:8010-8013), FastAPI + Analyst Workbench (:8000), Chainlit (:8001),
# Grafana Loki (:3100), Prometheus (:9090), and Grafana (:3001).
```

### Option B — Lightweight Single-Process Local Dev (Zero Docker Required)
```bash
cp .env.example .env && python scripts/init_env.py
python -m src.cli serve --host 127.0.0.1 --port 8000
```

- **Compliance Analyst Web Workbench:** `http://127.0.0.1:8000/`
- **Swagger OpenAPI Docs:** `http://127.0.0.1:8000/api/docs`
- **Health & Prometheus Metrics:** `http://127.0.0.1:8000/health` | `http://127.0.0.1:8000/metrics`

---

## Execution Modes & Evaluation Infrastructure

| Mode | Type | Description |
|---|---|---|
| `c0_fixed` | Deterministic | Fixed 14d / 4-hop scan, root + 3 counterparty KYC/registry, `compute_flow_conservation`, 3-way decision rule, 0 replans, 0 LLM calls. |
| `rule_engine` | Deterministic | Bounded replanning + proactive 365d counterparty history corroboration (`src/core/corroboration.py`) + explicit missing-data detection + evidence-weighted rubric (`allow_llm=False`). |
| `c1_single` | Live / Replay LLM | Versioned 6-slot prompt (`config/prompts/c1_investigator.yaml` v2.1.0), async OpenRouter tool-calling loop (`calc`, `replan_graph`, `finish`, MCP tools), Verifier v2 repair retries, transcript logging (`runs/<run_id>/transcripts.jsonl`). |
| `c2_multi` | Live / Replay LLM | Supervisor planning/replan + 4 RBAC-scoped specialists (`flow_tracer`, `benign_investigator`, `regulatory_analyst`, `reporter_critic`) with per-handoff sub-budgets. |

- **Benchmark Datasets:**
  - `golden_v2` base splits (`60` dev under `data/golden_v2/dev/`, `120` held-out under `eval/golden_v2/held_out/`, `30` adversarial challenge under `eval/golden_v2/challenge/`, disjoint IDs, shortcut baselines `<= 0.80`), incorporating `33` **IBM-inspired graph topologies (timestamps normalized to 2026, amounts rescaled to INR via fixed FX)** alongside synthetic Indian INR scatter-gather and electronic `SCATTER_GATHER_STRUCTURING_10L` STR cases.
  - `golden_v2` coverage expansion (`10` cases under `eval/golden_v2/coverage_expansion/`, `--split v2_expansion` / `held_out_expanded`), covering `4` corroborated benign multi-hop diamond/cycle look-alikes (`close_benign`), `3` PEP cases (`1` EDD `request_info` + `2` layering `escalate_str`), and `3` sanctions screening cases (`2` UAPA Section 51A / UNSC watchlist `escalate_str` + `1` near-name homonym false-positive `close_benign`), while keeping the original `120` held-out split cleanly separable for apples-to-apples baseline tracking.
  - `red_team_v2` (`132` security attacks including `90` memo prompt-injection payloads + `320` benign false-positive trap memos, kept separate so `golden_v2` memos remain free of label/override tokens) and Retrieval Benchmark v2 (`110` queries with `20%` unanswerable).
- **LLM Execution Modes:** `--llm live | record | replay | offline` via `src/llm/client.py` and `src/llm/replay.py`.
- **Cross-Family Quality Judge:** `eval/judge.py` (`google/gemini-3.1-flash-lite`, `temperature=0`, blinded worksheets, G1–G7 rubric, position-swap bias test, calibration CLI in `eval/calibration.py`).

---

## Verification, Keyless Replay & Evaluation Commands

```powershell
# Full CI verification gate (ruff, mypy --strict, full pytest suite, offline smoke replay & held-out zero-drift gates)
make verify

# Keyless offline reproduction of E1 smoke replay, E1 120+30 deterministic held-out, E2 red-team v2,
# Retrieval v2 benchmark, and automatic regeneration of docs/evaluation_report.md from JSON summaries
make replay

# Regenerate docs/evaluation_report.md from JSON summaries + print 4-pipeline retrieval benchmark report
make report
python -m src.cli retrieval-bench --report

# Run pre-registered experiments (YAML honours split, repeats, modes, budgets, and metrics)
python -m eval.run_eval --config E1
python -m eval.run_eval --config E2
python -m eval.run_eval --config E3
python -m eval.run_eval --config E4

# Single-alert CLI investigation (supports --llm live|record|replay|offline and --cassette)
python -m src.cli investigate ALT-2026-0412 --mode c1_single --llm replay --cassette eval/cassettes/e1_smoke_10.jsonl

# Check operational DB has 0 held-out leakage
python scripts/purge_operational_db.py --check
```

---

## Key Documentation

- **[Reproducible Evaluation Report (auto-generated from `summary.json`)](docs/evaluation_report.md)**
- **[Pre-Registered Experimental Protocol (E1–E4)](docs/preregistration.md)**
- **[System Architecture, Numbered `1..8` Walkthrough & Tool Schema Catalogue](docs/architecture.md)**
- **[STRIDE Threat Model & Residual Risks](docs/threat_model.md)**
- **[Memory Retention, Consent, Correction & Deletion Policy](docs/memory_policy.md)**
- **[Chronological Experiment & Design-Decision Log](docs/experiment_log.md)**
- **[Team Roles, Honesty Separations & Contribution Log](docs/contribution_log.md)**
- **[Live Demo Runbook & Deterministic Backup Plan](docs/demo_runbook.md)**
- **[Canonical Execution Traces & Failed-CI Gate Showcase](docs/traces_showcase.md)**
- **[12-Slide Final Presentation Outline](docs/slides_outline.md)**
- **[Regulatory Corpus v2 `[HUMAN]` Verification Checklist](data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md)**

---

## Limitations

1. **Synthetic Evaluation Data:** All `golden_v2` cases (`60` dev, `120` held-out, `30` challenge, plus `10` coverage-expansion PEP/sanctions/benign-diamond cases) and `red_team_v2` payloads are synthetic Indian INR benchmarks—including `33` **IBM-inspired graph topologies (timestamps normalized to 2026, amounts rescaled to INR via fixed FX)** paired with synthetic Indian KYC/registry records rather than real bank customer transactions. Raw export/answer-sheet CSVs (`exports/`) are strictly excluded from git, Docker images, and all agent/MCP/RAG paths. Performance on live institutional payment rails has not been measured.
2. **Pending `[HUMAN]` Labeling & Statutory Verification:**
   - Independent human adjudication templates for 40 ambiguous dev cases (`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and 60 blinded worksheets (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) remain empty awaiting human compliance annotators; judge–human Cohen's kappa is reported as `awaiting_human_annotations` until populated.
   - Regulatory passages in `data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` until verified against official Gazette of India / RBI / FIU-IND / FATF originals ([HUMAN_VERIFICATION_CHECKLIST.md](data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md)).
3. **Keyless Replay Scope:** `make replay` reproduces recorded LLM cassettes (`eval/cassettes/e1_smoke_10.jsonl`, `eval/cassettes/judge_smoke.jsonl`) plus the full deterministic held-out, E2 red-team v2, and Retrieval v2 suites without API keys. Running a full 120-case x 3-repeat live LLM sweep across `c1_single` and `c2_multi` requires a funded OpenRouter API key.
4. **Offline Dense Retrieval Backend:** Default CI dense retrieval uses deterministic L2-normalized float32 SVD embeddings over word, character 3/4-gram, and AML concept features so CI requires zero multi-GB model downloads. Neural embeddings (e.g. `BAAI/bge-m3`) are not bundled in CI.
5. **Decision-Support Only:** AuditGuard never files STRs autonomously, never freezes accounts, and prohibits criminal guilt assertions; every committed disposition requires an authenticated human reviewer signature and matching canonical SHA-256 payload hash.
