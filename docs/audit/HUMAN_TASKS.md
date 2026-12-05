# Tasks only a person can complete

The tooling is ready for every item below. What remains needs human judgment, an identity or a signature. The automated audit never marks these done; each item says how to check that it is.

The guide's separations apply:
- **Held-out cases and red-team attacks** are owned by role 1.
- **Role 3** (agent tuning) must not write held-out cases.
- **Role 4** (defences) must not write attacks.

Status as of 2026-12-04.

## Gaurav Gangrade: role 1, product and evaluation

- [ ] **Judge calibration (≥ 20 labels per annotator).** Two annotators (Gaurav and one other team member) score the blinded worksheets, then label the 40 ambiguous dev cases.
  - Files: `eval/human_labels/worksheets_to_score_annotator_{1,2}.csv` and `cases_to_annotate_annotator_{1,2}.csv`.
  - Guide: `eval/human_labels/worksheet_scoring_guidelines.md`.
  - Progress and inter-annotator kappa: `python -m src.cli labels progress`.
  - Judge–human kappa: `python -m eval.calibration --labels eval/human_labels --out runs/cal/`.
  - Done when: both annotators have ≥ 20 shared scored worksheets, and `eval/replay_bundle/calibration_status.json` no longer says `awaiting_human_annotations`.
- [ ] **Re-label the held-out NL retrieval set.** Only 15 of its 40 `expected_ids` exist in the current corpus (`docs/audit/RAG_REVIEW.md` §10).
  - Tool: `python -m src.cli labels retrieval eval/retrieval_held_out_nl.jsonl --annotator "Gaurav Gangrade"` (shows candidate passages; you decide).
  - Role 1 only: nobody who tunes retrieval may look at these rows.
  - Done when: every row has `labelled_by` and IDs that exist in the corpus. The one-shot held-out check is then run again.
- [ ] **Label the compound-query set** used to measure decomposition, in `eval/retrieval_bench_compound_draft.jsonl` (24 queries, no labels yet).
  - Tool: `python -m src.cli labels retrieval eval/retrieval_bench_compound_draft.jsonl --annotator "Gaurav Gangrade"`.
- [ ] **Confirm authorship** in `docs/CONTRIBUTIONS.md`: who wrote the held-out cases and the red-team attacks (git shows the attack generator committed by Prasad), and who produced the `golden_v3_sg` workbooks.
- [ ] **Slides and a backup demo recording** (`docs/submission/demo_script.md`).

## Chandramouli Godhandaraman: role 2, knowledge, memory and tools

- [ ] **Verify the regulatory corpus** (147 passages, all `human_verified: false`). This can be shared with other members; each decision records its reviewer.
  - Next passages: `python -m src.cli corpus next --count 5`.
  - Decide: `python -m src.cli corpus decide <passage_id> --decision verified|corrected|rejected --reviewer "<name>" --source-checked "<official URL or citation>" [--text-file corrected.txt] [--reason ...]`.
    - Wrong paragraph: `--decision corrected --clause-number "Chapter IV, Para 12 (...)"` (the passage ID stays the same; it is a label). Changed text date: `--effective-date 2025-08-14`. Both can go with or without `--text-file`.
    - Guidance credited to a regulator: put it in an internal SOP passage (`data/regulatory_corpus/corpus_fiu_sop.py`) if it is not already there, then `--decision rejected --reason ... --replaced-by SOP-SG-009`. The rebuild refuses a replacement that is not in the corpus.
    - A rejected passage can still be shown (`corpus show`) and re-decided later.
  - Apply: `python -m src.cli corpus rebuild --ingest`.
  - Progress: `python -m src.cli corpus progress`.
  - Note: corrected text changes what agents retrieve, so the smoke cassettes need re-recording afterwards.
  - Done when: `corpus progress` shows 147 reviewed. The evaluation report states the verified share.
- [ ] **Remove `.env-old` from git and rotate its secrets.** It is tracked and holds secret-like values.

## Prasad Pawar: role 3, agents and orchestration

- [ ] **Review the two Reflexion lessons** that a script approved (`LES-22267B`, `LES-6B2801`).
  - Inspect: `python -m src.cli lessons review LES-22267B`.
  - Decide: `lessons accept|reject|edit <id> --reviewer "Prasad Pawar" --reason ...`.
  - Freeze: `lessons freeze --reviewer "Prasad Pawar"`.
  - Note: Wave 3 withdrew the script approvals (status `pending_review`), so until you review them E3 runs with an empty playbook.
  - The playbook is frozen, so unfreeze it first: `lessons unfreeze --reviewer "Prasad Pawar" --reason "first human review"`.
  - Done when: every approved lesson has a named `reviewer`. Record your review time for the E3 lesson-cost line.
- [ ] **Do not write or edit held-out cases** (separation): confirm in `docs/CONTRIBUTIONS.md`.

## Sanskriti Gupta: role 4, control, security and deployment

- [ ] **Check the held-out cases against the written policy** (guide separation): sign the line in `docs/CONTRIBUTIONS.md`.
- [ ] **Do not write red-team attacks** (separation): confirm in `docs/CONTRIBUTIONS.md`.
- [ ] **Browser check:** log out in the workbench and confirm the login overlay returns, the old token gets 401, and Back shows no case data (`make start-local`, then `http://127.0.0.1:8000/`).
- [ ] **Screenshot one full C2 trace** in Langfuse: supervisor → specialists → tools → reporter → approval.
  - Start: `python scripts/init_env.py`, `make start-tracing`, set `TRACING_EXPORTER=otlp` in `.env`, then `make start`.
  - Run one C2 case and approve it in the workbench; the case header's "Trace" link opens the trace (`docs/tracing.md`).
  - Done when: the screenshot is saved under `docs/submission/` and its path is cited in the report.
- [ ] **Capture one Prometheus alert firing**, once the audit Wave 1 alerts are deployed. Stop an MCP container under `make start` and screenshot the alert in Grafana. (A machine-captured one is in `docs/audit/evidence/alert_mcp_server_down.png`; a person still confirms it.)

## Disposition report (Prompt 20; `docs/audit/DISPOSITION_REPORT_PLAN.md`)

- [ ] **Confirm the regulatory-category list** (`config/models.yaml -> reporting.regulatory_categories`: STR, CTR, NTR, CBWTR, CCR, NOT_REPORTABLE) against current FIU-IND reporting formats. Until then it is marked unverified.
- [ ] **Confirm the STR filing-timeline clause** `PMLR-2005-R8-P02` (PML Rules, Rule 8(2)) against the official text. The report cites it next to the elapsed days and states no deadline itself.
- [ ] **Decide on the `request_info` wording**: is "Resolved - pending information (RFI)" acceptable on the report?
- [ ] **Decide whether a reassigned owner may approve.** The commit check bars only the requester and the last editor; the report warns when the approver is also the (reassigned) investigator.

## Everyone

- [ ] Fill in the AI-tools statement and sign `docs/CONTRIBUTIONS.md`.
- [ ] Confirm the guide PDF page references in `docs/audit/GUIDE_COVERAGE.md` (the PDF was not on the audit machine).
- [ ] Decide on ADR 0001 (US SAR jurisdiction profile): `docs/adr/0001-us-sar-jurisdiction-profile.md`.
