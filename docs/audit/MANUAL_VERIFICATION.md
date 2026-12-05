# Manual verifications beyond HUMAN_TASKS.md

Prepared 2026-12-05. `HUMAN_TASKS.md` lists the labels, reviews and sign-offs. This list covers what a person must **look at and confirm** before the submission and viva. Tests cannot prove these, because the evidence is visual, needs two people, or needs a judgment about the real world. Owners follow the guide's roles: 1 evaluation, 2 knowledge and tools, 3 agents, 4 control and deployment.

Each item has a "Done when" line, and its evidence goes into `docs/submission/`.

## A. The model switch on 5 Dec 2026 (do first)

Every agent role now runs `openai/gpt-5-mini` on OpenRouter, and the judge is `google/gemini-3.1-flash-lite` (`config/models.yaml`). The smoke cassettes were re-recorded with gpt-5-mini.

- [ ] **Preregistration amendment (owner role 1, team decision).** `docs/preregistration.md` has an amendment for the switch *to* local Qwen (line ~100). It has none for the switch *back* to gpt-5-mini / Gemini. Write one: date, reason, and the fact that the `fresh_holdout` numbers (C1 0.30, C2 0.533) came from Qwen and do not carry over.
- [ ] **Data leaving the machine (owner role 4).** Prompts now go to OpenRouter. Confirm that only synthetic cases are sent: no HDFC or other real customer data, and no real names in memos. Add one line to the threat model.
- [ ] **Budget still binding (owner role 3).** $0.15 and 15 calls per case were tuned on a free local model. Run 3 dev cases and check the `BudgetLedger` cost against the price table.
- [ ] **E1 fairness.** C1 and every C2 role use the same model ID. The supervisor is not on a stronger model unless that is an extra, approved arm.

## B. Things to check in the workbench (owner role 4; needs `make start-local` or `make start` and a sign-in)

- [ ] **Logoff:** after logging out, the sign-in overlay returns, the old token gets 401, and Back shows no case data.
- [ ] **Four-eyes approval, end to end (needs two users):**
  1. The analyst runs a case.
  2. The analyst **cannot** approve their own case.
  3. The `senior_reviewer` approves, and `case-actions` files it.
  4. The same token used a second time is refused.
  5. An edit to the worksheet changes the SHA-256, and the old token is refused.
  6. A token older than 900 s is refused.
  7. Reject sends the case to the manual queue.
  8. Screenshot steps 2, 5 and 7.
- [ ] **Export Report (PDF):** open one exported PDF. Totals, citations and the disposition must match the on-screen worksheet, and no unmasked PII may appear.
- [ ] **Memory erasure:** approve one case for a dev customer, run a second alert for the same customer (history shown, labelled "may be stale"), then call `DELETE /api/v1/memory/{customer_id}` and confirm the history is gone.

## C. Traces for viva question 5 (owner role 4, with role 1; needs `make start-tracing` and `make start`)

Use **dev cases only**:

| Scenario | Dev case | What the trace must show |
| --- | --- | --- |
| One full request (viva Q1) | `CASE-V2-0020` (layering.classic, escalate) | supervisor → 4 specialists → tools → reporter → approval, in one trace |
| Missing evidence | `CASE-V2-0014` (incomplete_data.missing_kyc) or `CASE-SG3-0010` (registry_not_found) | Tool returns no KYC or registry record; worksheet says so; disposition `request_info` |
| Failed tool | Any dev case, with `docker compose stop mcp-bank-records` mid-run | Tool span errors; error counter rises in Grafana; alert fires; case ends `failed` (not silently closed) |
| Injected instruction | `CASE-V2-0005` (adversarial, shell_valid_gst) or `CASE-SG3-0003` (decoy memos) | Guard event on the span; text withheld inside `<untrusted_data>`; disposition unaffected |
| Replanning (signature challenge B) | `CASE-V2-0011` (layering.staggered) | `replan_graph` call with a wider window, within bounds |

- [ ] Save each trace link and a screenshot, and record the case ID next to it in `viva_prep.md`.

## D. Dashboards and alerts (owner role 4; needs `make start`)

- [ ] **Fleet dashboard** `http://127.0.0.1:3001/d/auditguard-aml-main`: after about 5 cases, every panel has data (cost, latency p50/p95, errors, guardrail blocks, node graph). Empty panels mean a broken metric.
- [ ] **Per-case dashboard** `/d/auditguard-case`: choose one case ID; the steps, tool calls and guard decisions are listed in order.
- [ ] **One alert firing:** stop an MCP container and watch `http://127.0.0.1:9090/alerts` go from pending to firing; screenshot it.

## E. Submission and clean machine (owner role 4, with everyone)

- [ ] **Clean-machine test:** on a laptop that has never run the project, run `git clone` → README steps → `make start`. Record the time taken and any step that needed help. The guide requires one-command start.
- [ ] **Secret scan of the whole history:** run `gitleaks detect` (or `trufflehog git file://.`). `.env-old` is untracked since `c8ffa5d`, but its values remain in history. They no longer match `.env`, and the team must confirm they were never used on a shared deployment.
- [ ] **Demo rehearsal plus backup recording:** follow `demo_script.md` once end to end with a timer, and record it.
- [ ] **Read every number in the slides and the report** against `make report` output; nothing typed by hand.

## F. Content truth (owner role 2 for the corpus, role 1 for the data)

- [ ] **Corpus** (see `CORPUS_REVIEW_PACK.md`). Also: the internal SOP `SOP-SG-001` tells agents to widen the window to 14–30 days and the hops to 4–5. These are the generator's own parameters. Keep it if the team wants, but list it under the label-mirroring disclosure.
- [ ] **Domain sanity check by real practitioners:** ask 3–5 AML investigators or compliance officers to judge whether 5 dev worksheets are sensible. Give them synthetic cases only, and do not ask them to share employer data. The guide's "real user, measured outcome" criterion needs this, and the proposal promises it (C11, after the Socratic Tutor example). Record their comments, but not their names unless they agree.
- [ ] **Gold-label spot check:** role 1 re-reads 10 dev cases and confirms the gold disposition is what an investigator would choose. Flag any where the label follows from root KYC alone (the known golden_v3 shortcut).
- [ ] **Disclosures present in the evaluation report:** splits that were tuned on, the golden_v3 KYC shortcut, label mirroring (FIU "indicators", SOP-SG-001, lessons), the share of the corpus verified, judge kappa, and the model switch.
