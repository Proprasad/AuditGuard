# Tasks only a person can complete

Code is ready for each item below; the remaining step needs human judgment, an identity, or access the automated audit did not have. Each row says what to do and how to check that it is done.

| # | Finding | What to do | Tooling (ready) | Done when |
|---|---|---|---|---|
| 1 | AG-13 judge calibration | Two annotators independently score the blinded worksheets, then adjudicate the 40 ambiguous dev cases | `eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`, `cases_to_annotate_annotator_{1,2}.csv`, `worksheet_scoring_guidelines.md`; then `python -m eval.calibration --labels eval/human_labels --out runs/cal/` | `eval/replay_bundle/calibration_status.json` leaves `awaiting_human_annotations`, and judge–human Cohen's kappa is reported (≥ 20 scored packets) |
| 2 | AG-03 / AG-04 lesson review | Review the two approved lessons (`LES-22267B`, `LES-6B2801`), which were approved by a script with no recorded human reviewer. Accept, edit or reject them, or regenerate candidates and review those | `python scripts/build_frozen_playbook.py` (writes pending candidates), then `python -m src.cli lessons list` / `accept` / `reject` / `edit` / `freeze --reviewer <you>` | Every approved lesson has a `reviewer` in `config/reflexion_playbook.json`, and E3's `lesson_report.lessons_without_human_reviewer` is empty |
| 3 | AG-31 contribution log | Record who did what (people and AI assistance) for the submission | `docs/CONTRIBUTIONS.md` (template below) | The file is filled in and signed off |
| 4 | Regulatory corpus | Verify passages against the official Gazette, RBI, FIU-IND and FATF sources | `data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md` | Verified passages carry `human_verified: true` |
| 5 | AG-08 held-out NL retrieval | Run the retrieval report once on the held-out natural-language set. The auditor does not open held-out material | `python -m src.cli retrieval-bench --report --bench eval/retrieval_held_out_nl.jsonl` (the lexicon is frozen by `retrieval.expansion_table_sha256`) | Numbers recorded in the evaluation report, without tuning anything afterwards |
| 6 | Q5 US SAR | Decide on ADR 0001 (currency-agnostic money is a breaking API change; it needs a verified US corpus) | [docs/adr/0001-us-sar-jurisdiction-profile.md](../adr/0001-us-sar-jurisdiction-profile.md) | ADR status set to Accepted or Rejected |
| 7 | AG-10 browser check | Click "Log out" in the workbench and confirm the login overlay returns, the old token gets 401, and Back shows no case data. Automation had no browser | `make start-local`, then open `http://127.0.0.1:8000/` | Checked in Chrome, Firefox or Safari |
| 8 | Full live sweep | Run the pre-registered E1/E3 live sweeps (120 held-out × 3 repeats) on a funded OpenRouter key | `python -m eval.run_eval --config E1` / `--config E3` | Results committed to `eval/replay_bundle/` and the report regenerated (`make report`) |

## `docs/CONTRIBUTIONS.md` template

```markdown
# Contributions

| Area | Person | Role | Notes (incl. AI assistance used) |
|---|---|---|---|
| Architecture & agent design |  |  |  |
| Deterministic core (graph math, verifier) |  |  |  |
| MCP servers & guardrails |  |  |  |
| Evaluation harness & datasets |  |  |  |
| Audit remediation (Waves 1–3) |  |  | Implemented with an AI coding assistant; reviewed by: |
| Human labelling / lesson review |  |  |  |
```
