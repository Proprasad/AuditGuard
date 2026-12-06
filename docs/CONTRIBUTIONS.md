# AuditGuard — Contribution Log

The guide requires a team of four with named roles, a contribution log kept from the first day, and two separations. Remaining `[TEAM]` fields are for the team to fill in, and each member signs off at the bottom.

## Team and roles

| Role (guide) | Owns in AuditGuard | Name | Signed off |
|---|---|---|---|
| 1. Product and evaluation lead | Problem, users, data policy; `golden_v3_sg` handover workbooks and importer (`data/generator_v3/`), legacy `golden_v2` generator and expected outcomes; held-out splits; red-team v2 attacks; judge calibration and human labels; E1–E4 results; demo script | Gaurav Gangrade | [ ] |
| 2. Knowledge, memory and tools engineer | Regulatory corpus and Retrieval v2 (`compliance_kb.py`, `retrieval_lexicon.py`, `neural_retrieval.py`); memory store and policy (`src/memory/`); the four FastMCP servers | Chandramouli Godhandaraman | [ ] |
| 3. Agents and orchestration engineer | LangGraph graphs (`src/agent/graph.py`), C0/rule_engine/C1/C2, supervisor and specialists, replanning, critique, Reflexion loop (`src/reflexion/`) | Prasad Pawar | [ ] |
| 4. Control, security and deployment engineer | Hooks and guardrails (`src/guardrails/`), approval gate (`src/api/services/approval.py`, `src/db/case_repo.py`), threat model, FastAPI and UI, Docker Compose, CI, Prometheus/Grafana/Loki, start/stop scripts | Sanskriti Gupta (named owner; unavailable because of an emergency, so the rest of the team did this role's work, see below) | [ ] |

**Role 4 coverage.** Sanskriti Gupta could not take part because of an emergency. Gaurav Gangrade, Chandramouli Godhandaraman and Prasad Pawar shared the role-4 work between them; the work log below credits each piece to the person who did it (the guardrail, approval-gate, observability and deployment work after 28 Nov is by Chandramouli Godhandaraman). Sanskriti Gupta remains a team member and signs off below.

## The two separations (guide)

- [ ] The person tuning the agents (role 3, Prasad Pawar) wrote **no** held-out cases. Held-out cases were written by: [TEAM: confirm; role 1 owner is Gaurav Gangrade]
- [ ] The people building the defences wrote **no** red-team attacks. Defences were built by: [TEAM: confirm; git shows Prasad Pawar (phases 0–5) and Chandramouli Godhandaraman (audit waves, from 28 Nov)]. Attacks were written by: [TEAM: confirm; git shows the red-team v2 generator `eval/build_red_team_v2.py` committed by Prasad Pawar]. Because role 4 was covered by the rest of the team, if the same person both built defences and wrote attacks, state it here as a deviation from the guide rather than ticking the box.
- [ ] Someone other than the case author checked the held-out cases against the written policy (role 4's check, covered by the rest of the team). Checked by: Prasad Pawar, date: 2026-12-06. He reads the held-out cases only after the configuration was frozen and the held-out E1 run was recorded (2026-12-06), so the check cannot have influenced tuning; any later tuning by him would make those cases development cases.

Dataset notes for these separations (see `docs/preregistration.md`):

- `golden_v3_sg` (primary since 2026-12-01): all 320 cases, held-out and challenge included, were generated outside the repository by the Kaggle-based generator in `data/golden_v3_sg_generator/` and handed over as workbooks. Generator and workbooks by: [TEAM: confirm, e.g. Gaurav Gangrade]. Tuning used v3 dev only; v3 held-out and challenge were scored after freezing.
- `golden_v2` (legacy): on 2026-11-30 the agents were tuned on every labeled case, held-out included (amendment of that date), so its held-out and challenge splits no longer separate tuner and evaluator. `fresh_holdout` was generated afterwards and never tuned on.

## Work log

Commit counts from `git shortlog -sne HEAD` at `4a76cd9` (2026-12-06): Chandramouli Godhandaraman 54, Prasad Pawar (commits as "Prasad") 34 (merge commits included). Gaurav Gangrade did not commit: he shared his code and data, which Chandramouli Godhandaraman and Prasad Pawar checked in. Map each piece of work to the person who did it, including members who did not commit.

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
| Guide-coverage audit and named team roles in this log | `31f99d5` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Every LLM prompt in versioned YAML, version-bump guard, token accounting | `a976cde` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Run-outcome counts in every evaluation, test runs kept out of the log, v3 shortcut cross-validation | `bc73fc0` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| MCP stdio transport through the adapters, connection map, pinned tool definitions | `8263fe3` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Human tooling: corpus review, labelling progress and lesson review commands | `e05d70f`, `d8c9d36` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| RAGAS ID-based context precision and recall | `6eb0931` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Long-term memory in a LangGraph `SqliteStore` injected into every graph | `5967644` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| OpenTelemetry tracing (one trace per investigation, redacted, optional Langfuse export) | `89267a8`, `459bcb3` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Monitoring: cost, latency, error, guardrail and graph metrics, Grafana dashboards, 13 tested alert rules | `2cef34c` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Dependency pin, `.env-old` removed from git (secrets rotated) | `fa82f2f`, `c8ffa5d` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Audit waves 2–3; `openai/gpt-5-mini` agents and cross-family `google/gemini-3.1-flash-lite` judge via OpenRouter | `917d90c` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| One retrieval pipeline everywhere: MiniLM in Qdrant + cross-encoder; LSA removed | `8e87280`, `40c4480` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| AML Investigation Disposition Report: model, storage, builder, renderers, API, CLI, UI, tests | `ec1602d`, `d2ba7e9`, `83084c1`, `3b6ac64`, `6ec505f` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Submission documents: slides, project brief, PDF (in `Submission Documents/`) | `2fbdc78` | [TEAM: confirm authors]; checked in by Chandramouli Godhandaraman | [TEAM] | [TEAM] |
| Prompt review (ReFLECT/PERFECT), A/B on the 96 v3 dev cases: C2 prompts kept (55 → 75 correct, McNemar p = 0.0008), C1 and the rest reverted; re-recorded cassettes | `298e3b1`, `da96683`, `55f09ea` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Per-run spending cap for evaluations | `6ee4f3d` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Configuration fingerprint in every run manifest; configuration frozen (tag `heldout-freeze-2026-12-05`) | `df7eff1` | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Held-out E1, live LLM, 1 repeat (192 + 32 challenge, about $13.86 in LLM calls), recorded in the evaluation report | `4a76cd9` | Run by Chandramouli Godhandaraman | Run and report generation with an AI coding assistant | [TEAM] |
| Submission clean-up: working audit notes and to-do lists removed, retrieval and disposition-report docs, submission docs brought up to date | commit that adds this row | Chandramouli Godhandaraman | Implemented with an AI coding assistant | [TEAM] |
| Human labelling (judge calibration, case adjudication) | — | Gaurav Gangrade (role 1 owner; pending) | none allowed | [TEAM] |
| Reflexion lesson review and freeze | — | Prasad Pawar (role 3 owner; pending) | none allowed | [TEAM] |
| Regulatory corpus verification | — | Gaurav Gangrade (pending) | [TEAM] | [TEAM] |
| Demo recording | — (video kept out of git; submitted separately) | [TEAM: confirm] | [TEAM] | [TEAM] |

## Pending human sign-offs

The tooling for each item is in the repository. Each needs a person's judgment, identity or signature, so nothing here is marked done by a script.

| Owner (role) | Item | How | Done when |
|---|---|---|---|
| Gaurav Gangrade (1) | Judge calibration: two annotators each score ≥ 20 blinded worksheets, then label the 40 ambiguous dev cases | `eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`, `cases_to_annotate_annotator_{1,2}.csv`; guide `eval/human_labels/worksheet_scoring_guidelines.md`; progress `python -m src.cli labels progress`; kappa `python -m eval.calibration --labels eval/human_labels --out runs/cal/` | `eval/replay_bundle/calibration_status.json` no longer says `awaiting_human_annotations` |
| Gaurav Gangrade (1) | Re-label the held-out natural-language retrieval set (only 15 of its 40 IDs exist in the current corpus); role 1 only | `python -m src.cli labels retrieval eval/retrieval_held_out_nl.jsonl --annotator "<name>"` | every row has `labelled_by` and valid IDs; the one-shot check is run again |
| Gaurav Gangrade (1) | Label the 24 compound queries used to measure `;` decomposition | `python -m src.cli labels retrieval eval/retrieval_bench_compound_draft.jsonl --annotator "<name>"` | no unlabelled rows |
| Gaurav Gangrade (1) | Verify the 147 regulatory passages against official sources (all `human_verified: false`) | `python -m src.cli corpus next --count 5`, `corpus decide <id> --decision verified\|corrected\|rejected --reviewer "<name>" --source-checked "<source>"`, `corpus rebuild --ingest`, `corpus progress`; checklist `data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md` | `corpus progress` shows 147 reviewed (corrected text changes retrieval, so re-record the smoke cassettes) |
| Prasad Pawar (3) | Review the two Reflexion lessons a script approved (`LES-22267B`, `LES-6B2801`; withdrawn to `pending_review`), then freeze | `python -m src.cli lessons unfreeze --reviewer "<name>" --reason "first human review"`, `lessons review <id>`, `lessons accept\|reject\|edit <id> --reviewer "<name>" --reason ...`, `lessons freeze --reviewer "<name>"` | every approved lesson has a named reviewer; then E3 can run |
| Chandramouli Godhandaraman (2) | Browser check of logout: login overlay returns, the old token gets 401, Back shows no case data | `make start-local`, `http://127.0.0.1:8000/` | confirmed here |
| Chandramouli Godhandaraman (2) | Screenshot one full C2 trace in Langfuse | `make start-tracing`, `TRACING_EXPORTER=otlp` in `.env`, `make start`; run and approve one C2 case (`docs/tracing.md`) | screenshot under `docs/submission/` |
| Chandramouli Godhandaraman (2) | Confirm the captured Prometheus alert (`docs/images/alert_mcp_server_down.png`) on a live stack | `make start`, `docker compose stop mcp-compliance-kb` (`docs/monitoring.md`) | confirmed here |
| Prasad Pawar (3) | Confirm the disposition-report items: regulatory-category list, the STR timeline clause `PMLR-2005-R8-P02`, the `request_info` wording, and whether a reassigned owner may approve | `docs/disposition_report.md`, "Not yet verified" | each item decided |
| Gaurav Gangrade (1) | Decide on ADR 0001 (US SAR jurisdiction profile) | `docs/adr/0001-us-sar-jurisdiction-profile.md` | accepted or rejected |
| Prasad Pawar (3) | Check the held-out cases against the written policy (role 4's check) | `eval/golden_v3_sg/held_out/`, `eval/golden_v3_sg/challenge/` against `docs/preregistration.md` and `config/models.yaml` | date recorded in the separations above |
| Everyone | Confirm the two separations above, fill in the AI-tools statement, and sign below | this file | all boxes ticked and signed |

## Statement on AI tools (guide, last page)

AI coding tools wrote parts of the implementation. The team did the problem framing, design, evaluation and interpretation ourselves, specifically: [TEAM: one or two sentences each].

## Sign-off

| Name | Date | Signature |
|---|---|---|
| Gaurav Gangrade | 2026-12-06 | |
| Chandramouli Godhandaraman | 2026-12-06 | |
| Prasad Pawar | 2026-12-06 | |
| Sanskriti Gupta | 2026-12-06 | |
