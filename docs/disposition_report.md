# AML Investigation Disposition Report: design and field-to-source map

The disposition report gives compliance one record per investigation: what was alerted, what the AI recommended, what a person decided and why, and the full audit trail. It is a read-side feature: no LLM or network call, and the hashed worksheet payload is never changed. This page covers:
- the facts in the code the design rests on;
- the field-to-source map;
- the mapping tables and the computed report status;
- what was built, and what is not yet verified.

## Design facts (verified in the code)

| Finding | Where | Consequence for the report |
|---|---|---|
| The investigator is already recorded: `register_thread` writes an `investigation_requested` audit row whose `actor` is the JWT `sub`, for both `POST /investigations` and `/investigations/run` | `src/api/services/runner.py`, `src/db/case_repo.py::requester_of` | The default owner comes from that row; nothing new is stored at start. Threads without the row show "Unassigned (pre-dates assignment tracking)". |
| There is no reassignment concept | none | New table `investigation_assignments`, endpoint restricted to `senior_reviewer` / `admin`, with audit. |
| Four-eyes is enforced only at commit: the requester and the last editor may not approve (`maker_checker_conflict`, error `SELF_APPROVAL_FORBIDDEN`) | `src/db/case_repo.py` | The report shows a warning when the approver equals the investigator, the requester or the editor. It does not add a new block. A reassigned owner is not covered by the commit check (see "Not yet verified"). |
| The alert risk level is not data: `alert_from_db` sets `RiskLevel.HIGH` for every alert, and the `alerts` table has no risk column | `src/api/deps.py` | Shown as "HIGH (set for every alert at intake; the source alert carries no risk level)". |
| The assessment score is not calibrated: judge and human calibration are `awaiting_human_annotations` | `eval/replay_bundle/calibration_status.json`, `docs/evaluation_report.md` | Labelled "the model's assessment score for the recommended disposition (not calibrated)". |
| An analyst edit overwrites the worksheet row and the checkpoint. The audit row keeps only the old and new hashes. | `src/db/case_repo.py::update_worksheet_content`, `src/api/services/approval.py::apply_edit` | AI recommendation (disposition, score) is recovered from the terminal `interrupt_required` / `verification_failed` event. The original rationale text is lost for past edits ("not recorded"). Future edits record the previous disposition and rationale in the audit row's `details_json`, which lies outside the hashed worksheet. |
| Stored `content_json` is exactly `DispositionWorksheet.canonical_payload()`; `compute_hash()` reproduces `payload_hash` | `src/mcp_servers/case_actions.py::draft_disposition_report` | Integrity: `compute_hash()` over the stored content, plus an exact key-set check, compared with `worksheets.payload_hash` and `cases.payload_hash`. |
| There is no STR filing record, regulatory category or alert category | none | New `str_filings` table; config lists in `config/models.yaml -> reporting`. |
| All alert rules are scatter-gather: `SCATTER_GATHER`, `SCATTER_GATHER_STRUCTURING_10L`, `SCATTER_GATHER_900K`, `SCATTER_GATHER_1250K` | `alerts.rule_triggered` | All map to `TRANSACTION_MONITORING` via config. Customer PEP, sanctions and KYC-tier flags in the network are secondary screening flags. |
| Erasure overwrites `worksheets.content_json`, `cases.worksheet_json`, `thread_checkpoints.state_json`, `investigation_events.payload_json` and the thread's `audit_logs.details_json` with `{"redacted": true, "reason": "right_to_erasure", ...}` | `src/api/services/erasure.py` | The builder detects the marker and shows "[REDACTED: right to erasure]" instead of data. |
| The STR filing-timeline clause is in the corpus: `PMLR-2005-R8-P02`, Rule 8(2), seven working days | `data/regulatory_corpus/indian_aml_corpus.jsonl` | Cited by passage ID next to the elapsed days. Corpus passages are not yet verified against the official text, so the report says so and states no deadline of its own. |
| Tipping-off and prohibited-claims checks exist | `src/core/verifier_patterns.py::check_tipping_off`, `check_prohibited_claims` | Run over every free-text block rendered; hits are flagged, never dropped. |
| MCP is not needed: the report is a read-side API feature | none | No tool schema, `docs/tool_catalogue.md` or tool-definition lock change. |

## Field-to-source map

| # | Field | Source today | Exists? | New storage or input |
|---|---|---|---|---|
| 1 | Alert ID | `thread_checkpoints.alert_id`. Secondary references: `thread_id`, `worksheet_id`, `cases.case_id`, `mode`. | Yes | None |
| 2 | Alert Type | `alerts.rule_triggered` (also `state.alert.rule_name`) | Rule only | `reporting.alert_categories` in config: rule -> `AlertCategory` + typology label. Screening flags from `customers.pep_flag`, `sanctions_flag` and `kyc_tier` over the alert's network accounts. |
| 3 | Risk Score | Alert risk level from `state.alert.risk_level` (always HIGH, see above). Assessment score from worksheet `confidence_score`. | Partly | None (labelled honestly) |
| 4 | Disposition Decision | AI recommendation from the terminal event's `recommended_disposition`. Final recommendation from the current `worksheets.content_json`. Human decision from `cases.disposition` (approve) or `worksheets.reviewer_decision = 'rejected'`. | Yes | Edit audit rows now record old and new disposition |
| 5 | Decision Rationale | `recommendation_rationale`, `analyst_notes`, `edited_by` / `edited_at`, `worksheets.reviewer_notes`, `regulatory_citations` with `verification_status`, hypothesis `evidence_ids` | Partly (original text lost after past edits) | Edit audit rows now record the previous rationale |
| 6 | Investigator Assigned | `investigation_requested` audit row (`actor`). Approver from `cases.approver_id` or `worksheets.reviewer_id`. | Starter yes, reassignment no | `investigation_assignments` + `POST /api/v1/investigations/{thread_id}/assignment` |
| 7 | Resolution Date | `cases.committed_at`; rejection from the `disposition_rejected_by_human` audit row | Yes | None (IST shown as UTC+05:30) |
| 8 | SAR / STR filed | none | No | `str_filings` (append-only) + `POST /api/v1/cases/{case_id}/str-filing` |
| 9 | Regulatory Category | none | No | `reporting.regulatory_categories` in config; recorded on the STR filing row |
| 10 | Audit Notes | `audit_logs` (thread and case), `investigation_events`, `approval_tokens`, `worksheets` (revision, hash), new assignment and filing rows, erasure marker | Yes | None |

## Mapping tables

### Disposition -> report outcome (`src/reporting/mappings.py::report_outcome`)

| Internal | Legacy value | Report outcome |
|---|---|---|
| `escalate_str` | `ESCALATE_STR_REVIEW` | Escalated: STR review |
| `close_benign` | `CLOSE_BENIGN` | Closed: no suspicion |
| `request_info` | `INSUFFICIENT_DATA` | Resolved: pending information (RFI) |
| `rejected` | `REJECTED` | Returned: reviewer rejected the worksheet |
| `pending` / none | none | Open: awaiting human review |

### Rule -> alert category (`config/models.yaml -> reporting.alert_categories`)

| Rule | Category | Typology label |
|---|---|---|
| `SCATTER_GATHER` | TRANSACTION_MONITORING | scatter-gather |
| `SCATTER_GATHER_900K` | TRANSACTION_MONITORING | scatter-gather (INR 9 lakh threshold) |
| `SCATTER_GATHER_1250K` | TRANSACTION_MONITORING | scatter-gather (INR 12.5 lakh threshold) |
| `SCATTER_GATHER_STRUCTURING_10L` | TRANSACTION_MONITORING | scatter-gather structuring (below INR 10 lakh) |
| anything else | OTHER (raw rule name shown, warning logged) | none |

### Regulatory categories (`config/models.yaml -> reporting.regulatory_categories`; NOT verified)

`STR` suspicious transaction report, `CTR` cash transaction report, `NTR` non-profit organisation transaction report, `CBWTR` cross-border wire transfer report, `CCR` counterfeit currency report, `NOT_REPORTABLE` no FIU-IND report. The list is not yet confirmed against current FIU-IND reporting formats, and the report marks it unverified.

## Report status (computed, never stored)

- `DRAFT`: no human decision (no committed case, worksheet not rejected). The report says "DRAFT: not a decision".
- `DECIDED`: a human decision exists, but the report is not final. Either the worksheet was returned (rejected; no case), or the case is an escalation without a recorded STR filing decision.
- `FINAL`: a committed case whose conditional fields are satisfied. For `close_benign` / `request_info` that is immediately; for `escalate_str` it needs a recorded filing (Y with reference and date, or N with a reason).

## Not yet verified (needs a compliance officer)

1. The regulatory-category list, against current FIU-IND reporting formats.
2. The STR filing-timeline clause `PMLR-2005-R8-P02`, against the official PML Rules text.
3. The wording "Resolved: pending information (RFI)" for `request_info`.
4. Whether a reassigned owner should also be barred from approving at commit; today only the requester and the last editor are.

## As built

| Output | Where |
|---|---|
| Report model and config | `src/reporting/models.py`, `src/core/reporting_policy.py`, `config/models.yaml -> reporting` |
| Builder (read-only) | `src/reporting/builder.py`, `repo.py`, `audit_trail.py`, `mappings.py` |
| Human-entered records | `src/reporting/records.py`, `src/db/report_repo.py`; tables `investigation_assignments`, `str_filings` |
| Renderers | `src/reporting/render_html.py`, `src/reporting/register.py` |
| API | `GET /api/v1/investigations/{thread_id}/report`, `.../report.html` (and the old `.../export`), `GET /api/v1/reports?status=&category=&from=&to=&format=json\|csv&limit=&offset=`, `POST /api/v1/investigations/{thread_id}/assignment`, `POST /api/v1/cases/{case_id}/str-filing` |
| CLI | `auditguard reports export --all\|--thread ID --format html\|json\|csv --out DIR` (`make reports`) |
| UI | sidebar **Disposition Reports** (`src/ui/static/js/reports-view.js`), the **Disposition report** button |
| Tests | `tests/test_disposition_report.py`, `tests/test_disposition_report_api.py`, `tests/test_frontend_integrity.py::test_reports_view_contract` |

Design choices worth knowing:
- **Report hash:** SHA-256 over the canonical JSON of the report without `generated_at`, so regenerating an unchanged report gives the same hash. It does change while an escalation waits for its STR decision, because the elapsed days are part of the report.
- **Identity:** identity fields in a request body are refused (422), never used.
- **Free text:** reasons in filings and assignments are screened before they are stored. Text that was stored earlier is screened at render time and flagged in the report, never dropped.
- **MCP:** nothing changed: no tool schema, no catalogue and no tool-definition lock.
- **Backfill:** `auditguard reports export --all` rendered all 14 threads in the local DB (all DRAFT; no case committed yet). The output is in `runs/reports/`, which git ignores.
