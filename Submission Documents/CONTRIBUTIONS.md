# AuditGuard — Contribution Log

The guide requires a team of four with named roles, a contribution log kept from the first day, and two separations. Remaining `[TEAM]` fields are for the team to fill in, and each member signs off at the bottom.

## Team and roles

| Role (guide) | Owns in AuditGuard | Name | Signed off |
|---|---|---|---|
| 1. Product and evaluation lead | Problem, users, data policy; `golden_v3_sg` handover workbooks and importer (`data/generator_v3/`), legacy `golden_v2` generator and expected outcomes; held-out splits; red-team v2 attacks; judge calibration and human labels; E1–E4 results; demo script | Gaurav Gangrade | [ ] |
| 2. Knowledge, memory and tools engineer | Regulatory corpus and Retrieval v2 (`compliance_kb.py`, `retrieval_lexicon.py`, `neural_retrieval.py`); memory store and policy (`src/memory/`); the four FastMCP servers | Chandramouli Godhandaraman | [ ] |
| 3. Agents and orchestration engineer | LangGraph graphs (`src/agent/graph.py`), C0/rule_engine/C1/C2, supervisor and specialists, replanning, critique, Reflexion loop (`src/reflexion/`) | Prasad Pawar | [ ] |
| 4. Control, security and deployment engineer | Hooks and guardrails (`src/guardrails/`), approval gate (`src/api/services/approval.py`, `src/db/case_repo.py`), threat model, FastAPI and UI, Docker Compose, CI, Prometheus/Grafana/Loki, start/stop scripts | Sanskriti Gupta | [ ] |

## The two separations (guide)

- [ ] The person tuning the agents (role 3, Prasad Pawar) wrote **no** held-out cases. Held-out cases were written by: [TEAM: confirm; role 1 owner is Gaurav Gangrade]
- [ ] The person building the defences (role 4, Sanskriti Gupta) wrote **no** red-team attacks. Attacks were written by: [TEAM: confirm; git shows the red-team v2 generator `eval/build_red_team_v2.py` committed by Prasad Pawar]
- [ ] Role 4 (Sanskriti Gupta) checked the held-out cases against the written policy. Checked by: [TEAM], date: [TEAM]

Dataset notes for these separations (see `docs/preregistration.md`):

- `golden_v3_sg` (primary since 2026-12-01): all 320 cases, held-out and challenge included, were generated outside the repository by the Kaggle-based generator in `data/golden_v3_sg_generator/` and handed over as workbooks. Generator and workbooks by: [TEAM: confirm, e.g. Gaurav Gangrade]. Tuning used v3 dev only; v3 held-out and challenge were scored after freezing.
- `golden_v2` (legacy): on 2026-11-30 the agents were tuned on every labeled case, held-out included (amendment of that date), so its held-out and challenge splits no longer separate tuner and evaluator. `fresh_holdout` was generated afterwards and never tuned on.

## Work log

Commit counts from `git shortlog -sne HEAD` at `9b6884a`: Prasad Pawar (commits as "Prasad") 34, Chandramouli Godhandaraman 26 (merge commits included). Gaurav Gangrade did not commit: he shared his code and data, which Chandramouli Godhandaraman and Prasad Pawar checked in. Map each piece of work to the person who did it, including members who did not commit.

| Area / phase | Commit(s) | Person(s) | AI assistance used | Reviewed by |
|---|---|---|---|---|
| Phase 0: skeleton, config, Makefile, CI gate | `ca56908` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 1: `golden_v2` generator, anti-shortcut baselines, annotation workflow | `7deb5af` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 2: LLM client and replay, Decimal calc, C1/C2 loops, rule engine, fair C0 | `b1e9820` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 3: Verifier v2 | `1b14824` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 4: cross-family judge, rubric, calibration packet | `7448b24` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 5: E1–E4 runner, statistics, red-team v2, Reflexion | `4288349` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 6: Retrieval v2 corpus and benchmark | `f38d60c` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 7: rule-engine corroboration and missing-data detection | `f77fe8d` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Phase 8: report generator, replay bundle, docs | `f7c59db` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| C1/C2 restructure, UI | `930b0d6`, `6401571` | Prasad Pawar (commit author; [TEAM]: add co-authors, including any code shared by Gaurav Gangrade) | [TEAM] | [TEAM] |
| Audit waves 1–3 | `96c0f4c`, `f30153a`, `1e5781b` | Chandramouli Godhandaraman (commit author) | Implemented with an AI coding assistant | [TEAM] |
| Audit V2 remediation | `190bfdb` | Chandramouli Godhandaraman (commit author) | Implemented with an AI coding assistant | [TEAM] |
| Submission pack, contribution and experiment logs | `2713989` | Chandramouli Godhandaraman | Drafted with an AI coding assistant | [TEAM] |
| Resumable experiment runs | `196e53b` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| `golden_v2` data port from `dev-data-gaurav` (data authored on that branch) | `d0444ac` | Data and code: Gaurav Gangrade (shared; `dev-data-gaurav`); checked in by Chandramouli Godhandaraman | Port implemented with an AI coding assistant | [TEAM] |
| Local-model runtime (Qwen agents, Gemma judge), all-labeled tuning, `fresh_holdout` split | `d1537bd`, `c88ad89`, `7a55634` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| `golden_v3_sg` adoption: workbook importer, FX/bank schema (DB v5), eval wiring, PII-masking fix | `9bad9a8` | Import: Chandramouli Godhandaraman; workbooks and generator: [TEAM: confirm] | Implemented with an AI coding assistant | [TEAM] |
| v3 tuning: corroboration rules (C0, rule engine), C1 prompt 2.3–2.4, `finish` repair, C2 supervisor facts | `ecd5f99`, `0b8dd1f` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Disposition guard, C2 reporter rules, C1 second repair, v3 and v2 smoke cassettes, report | `9cff0bb` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| SQLite-only persistence (PostgreSQL removed) | `91babea` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| C1 targeted repair feedback for unknown evidence IDs | `2d4fd9c` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Replay argument fix; corpus source-link fixes; re-recorded smoke cassettes | `6219ace`, `cee656e` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| RAG review Stage 1 + Wave 1 measurement harness | `5dcd907` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| MCP client on LangChain MCP adapters | `4ee9cba` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| RAG Waves 2–3: cross-encoder default, keyless profile, Qdrant, `as_of_date`, tests, held-out NL check | `9b6884a` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Full guide audit (`docs/audit/FULL_AUDIT.md`, `GUIDE_COVERAGE.md`) | commit that adds this row | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Human labelling (judge calibration, case adjudication) | — | Gaurav Gangrade (role 1 owner; pending) | none allowed | [TEAM] |
| Reflexion lesson review and freeze | — | Prasad Pawar (role 3 owner; pending) | none allowed | [TEAM] |
| Regulatory corpus verification | — | Chandramouli Godhandaraman (role 2 owner; pending) | [TEAM] | [TEAM] |
| Slides, demo recording | — | Gaurav Gangrade (role 1 owner; pending) | [TEAM] | [TEAM] |

## Statement on AI tools (guide, last page)

AI coding tools wrote parts of the implementation. The team did the problem framing, design, evaluation and interpretation ourselves, specifically: [TEAM: one or two sentences each].

## Sign-off

| Name | Date | Signature |
|---|---|---|
| Gaurav Gangrade | | |
| Chandramouli Godhandaraman | | |
| Prasad Pawar | | |
| Sanskriti Gupta | | |
