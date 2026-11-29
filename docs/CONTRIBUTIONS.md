# AuditGuard — Contribution Log

The guide requires a team of four with named roles, a contribution log kept from the first day, and two separations. Fill in every `[TEAM]` field. Each member signs off at the bottom.

## Team and roles

| Role (guide) | Owns in AuditGuard | Name | Signed off |
|---|---|---|---|
| 1. Product and evaluation lead | Problem, users, data policy; `golden_v2` generator and expected outcomes; held-out split; red-team v2 attacks; judge calibration and human labels; E1–E4 results; demo script | [TEAM] | [ ] |
| 2. Knowledge, memory and tools engineer | Regulatory corpus and Retrieval v2 (`compliance_kb.py`, `retrieval_lexicon.py`, `neural_retrieval.py`); memory store and policy (`src/memory/`); the four FastMCP servers | [TEAM] | [ ] |
| 3. Agents and orchestration engineer | LangGraph graphs (`src/agent/graph.py`), C0/rule_engine/C1/C2, supervisor and specialists, replanning, critique, Reflexion loop (`src/reflexion/`) | [TEAM] | [ ] |
| 4. Control, security and deployment engineer | Hooks and guardrails (`src/guardrails/`), approval gate (`src/api/services/approval.py`, `src/db/case_repo.py`), threat model, FastAPI and UI, Docker Compose, CI, Prometheus/Grafana/Loki, start/stop scripts | [TEAM] | [ ] |

## The two separations (guide)

- [ ] The person tuning the agents (role 3) wrote **no** held-out cases. Held-out cases were written by: [TEAM]
- [ ] The person building the defences (role 4) wrote **no** red-team attacks. Attacks were written by: [TEAM]
- [ ] Role 4 checked the held-out cases against the written policy. Checked by: [TEAM], date: [TEAM]

## Work log

Commit counts from `git shortlog -sne HEAD` at `190bfdb`: Prasad 34, Chandramouli Godhandaraman 8. Commits show only who pushed. Map each piece of work to the person who did it, including members who did not commit.

| Area / phase | Commit(s) | Person(s) | AI assistance used | Reviewed by |
|---|---|---|---|---|
| Phase 0: skeleton, config, Makefile, CI gate | `ca56908` | [TEAM] | [TEAM] | [TEAM] |
| Phase 1: `golden_v2` generator, anti-shortcut baselines, annotation workflow | `7deb5af` | [TEAM] | [TEAM] | [TEAM] |
| Phase 2: LLM client and replay, Decimal calc, C1/C2 loops, rule engine, fair C0 | `b1e9820` | [TEAM] | [TEAM] | [TEAM] |
| Phase 3: Verifier v2 | `1b14824` | [TEAM] | [TEAM] | [TEAM] |
| Phase 4: cross-family judge, rubric, calibration packet | `7448b24` | [TEAM] | [TEAM] | [TEAM] |
| Phase 5: E1–E4 runner, statistics, red-team v2, Reflexion | `4288349` | [TEAM] | [TEAM] | [TEAM] |
| Phase 6: Retrieval v2 corpus and benchmark | `f38d60c` | [TEAM] | [TEAM] | [TEAM] |
| Phase 7: rule-engine corroboration and missing-data detection | `f77fe8d` | [TEAM] | [TEAM] | [TEAM] |
| Phase 8: report generator, replay bundle, docs | `f7c59db` | [TEAM] | [TEAM] | [TEAM] |
| C1/C2 restructure, UI | `930b0d6`, `6401571` | [TEAM] | [TEAM] | [TEAM] |
| Audit waves 1–3 | `96c0f4c`, `f30153a`, `1e5781b` | [TEAM] | Implemented with an AI coding assistant | [TEAM] |
| Audit V2 remediation | `190bfdb` | [TEAM] | Implemented with an AI coding assistant | [TEAM] |
| Human labelling (judge calibration, case adjudication) | — | [TEAM] | none allowed | [TEAM] |
| Reflexion lesson review and freeze | — | [TEAM] | none allowed | [TEAM] |
| Regulatory corpus verification | — | [TEAM] | [TEAM] | [TEAM] |
| Slides, demo recording | — | [TEAM] | [TEAM] | [TEAM] |

## Statement on AI tools (guide, last page)

AI coding tools wrote parts of the implementation. The team did the problem framing, design, evaluation and interpretation ourselves, specifically: [TEAM: one or two sentences each].

## Sign-off

| Name | Date | Signature |
|---|---|---|
| [TEAM] | | |
| [TEAM] | | |
| [TEAM] | | |
| [TEAM] | | |
