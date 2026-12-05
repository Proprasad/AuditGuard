# Regulatory corpus review pack: for Chandramouli (role 2)

Prepared 2026-12-05 for the 147 external passages in `data/regulatory_corpus/indian_aml_corpus.jsonl`. The 20 internal SOP passages are out of scope.

**This pack decides nothing.** It is a machine pre-check of each passage's *reference*: does the cited clause exist and cover the topic? It does **not** check the wording against the official text. You make every decision with `python -m src.cli corpus decide`, recording the official source you compared. The full detail per passage is in `CORPUS_REVIEW_PACK.csv`.

## What the pre-check found

| Pre-check | Passages | What it means | Likely decision for you to confirm |
|---|---|---|---|
| `NOT_FOUND` | 7 | No such provision in the cited document; the content is AuditGuard guidance attributed to a regulator | reject, or move the text into an internal SOP passage |
| `LIKELY_INVENTED` | 3 | Indicator carries specific numbers that match the synthetic data generator | reject (and disclose in the evaluation report) |
| `WRONG_REF` | 20 | Topic exists, but under a different paragraph or chapter | corrected (fix `clause_number`) |
| `UNVERIFIABLE_PUBLIC` | 17 | FIU-IND red-flag text is not published in this form | verify only if you hold the FIU-IND document; otherwise re-label as internal |
| `CHECK` | 31 | Reference plausible; the title or text adds interpretation | read the official clause; corrected if gloss is present |
| `REF_OK` | 69 | Clause exists and matches the topic | read the official clause; verified if the wording is faithful |

**Interpretation mixed into regulatory text.** 102 of 147 passages contain sentences about alerts, investigators, escalation, scatter-gather or benign look-alikes. That is AuditGuard guidance, not regulation. When a passage is attributed to RBI, PMLA or FATF, a cited worksheet then presents our own rules as regulatory text. The CSV column `first_gloss_sentence` shows the first such sentence. The cleanest correction: keep the statutory sentences in the regulatory passage, and move the guidance into the matching internal SOP.

**Label mirroring (disclose this).** The three `LIKELY_INVENTED` FIU-IND indicators match the generator's parameters (`data/generator_v2/families.py`: delayed consolidation 8–26 days, fee 1–14.5%, `replan_required` when the window is over 7 days or the fee over 10%). Reflexion lessons LES-22267B and LES-6B2801 use the same numbers. Retrieval then hands the agent the generator's own rule, dressed as regulation. Spec 19, area 3, requires this to be disclosed.

**Dates.** RBI passages say `effective_date` 2024-01-04, but the RBI page shows the Master Direction last updated **14 Aug 2025**. Compare against the current version, and update `effective_date` where the text changed.

## Suggested order (rough time estimates)

1. The 10 `NOT_FOUND` and `LIKELY_INVENTED` passages: quick rejects, or moves to an SOP (about 15 min).
2. The 20 `WRONG_REF` passages: fix the clause numbers; the pack names the correct paragraph (about 45 min).
3. The 17 FIU-IND passages: decide once, as a group, whether you can cite a real FIU-IND document.
4. The 31 `CHECK` and 69 `REF_OK` passages: open the official text and compare the wording, source by source, so each document is opened once.

## Official sources to compare against

- RBI Master Direction – KYC, 2016 (updated 14 Aug 2025): https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566
- PMLA 2002: https://www.indiacode.nic.in/handle/123456789/2036
- PML (Maintenance of Records) Rules 2005: https://fiuindia.gov.in/files/AML_Legislation/notification.html
- FATF Recommendations: https://www.fatf-gafi.org/en/publications/Fatfrecommendations/Fatf-recommendations.html
- RBI PA/PG Guidelines, 17 Mar 2020: https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=11822
- Chit Funds Act 1982: https://www.indiacode.nic.in/handle/123456789/1797

RBI paragraph mapping: taken from the RBI page's own paragraph list (fetched 2026-12-05). Statute and FATF checks are structural only (does the section or Recommendation exist); read the text before marking anything `verified`.

## Commands

```bash
python -m src.cli corpus show <passage_id>
python -m src.cli corpus decide <passage_id> --decision rejected --reviewer "Chandramouli Godhandaraman" --source-checked "<URL>" --reason "No such provision in RBI MD KYC 2016 (as of 14 Aug 2025)"
python -m src.cli corpus decide <passage_id> --decision corrected --reviewer "..." --source-checked "<URL> Para 12" --text-file corrected.txt
python -m src.cli corpus progress
python -m src.cli corpus rebuild --ingest   # then re-record the smoke cassettes
```

## Passages that need a decision first

| Passage | Clause cited | Pre-check | Note |
|---|---|---|---|
| `RBI-KYC-2016-P51-P02` | Chapter IX, Para 51-53 (Sanctions Homonym & Near-Name False-Positive Disambiguation) | `NOT_FOUND` | No homonym-disambiguation rule; closest is Para 54A (screening technology). Gloss. |
| `RBI-KYC-2016-P38-P03` | Chapter V, Para 38 (Avoiding Single-Attribute Disposition Shortcuts) | `NOT_FOUND` | No such RBI provision; AuditGuard guidance. Re-label or reject. |
| `RBI-KYC-2016-P56-P02` | Chapter VI & X, Para 56 (Distinguishing Benign Charity Pools from Layering) | `NOT_FOUND` | No such provision; AuditGuard guidance. |
| `RBI-KYC-2016-P16-P03` | Chapter VI (Corporate Payroll & Employer Account Verification) | `NOT_FOUND` | No RBI payroll-verification provision; AuditGuard SOP content. |
| `RBI-KYC-2016-P16-P04` | Chapter VI (Family & Social Event Merchant Settlements) | `NOT_FOUND` | No RBI provision on wedding / social-event settlements; AuditGuard SOP content. |
| `RBI-KYC-2016-P35-P04` | Chapter VI, Para 35 (Corroborating Commercial Settlements) | `NOT_FOUND` | No RBI provision on corroborating commercial settlements; reads as AuditGuard guidance. Re-label as internal SOP or reject. |
| `RBI-KYC-2016-P35-P06` | Chapter VI, Para 35 (Trade & Wholesale Settlement Verification) | `NOT_FOUND` | No such RBI provision; gloss. |
| `FIU-IND-RFI-BA-04` | Banking Indicator — Intermediary Mule Fee Skimming (5%-12% Retention) | `LIKELY_INVENTED` | Specific number in the indicator title; matches the synthetic data generator (generator_v2: consolidation 8-26 days, fee 1-14.5%, replan if >7 days or >10%). FIU-IND red flags are shared with REs, not public in this form. |
| `FIU-IND-RFI-BA-05` | Banking Indicator — Multi-Tier 4-to-5 Hop Shell Layering | `LIKELY_INVENTED` | Specific number in the indicator title; matches the synthetic data generator (generator_v2: consolidation 8-26 days, fee 1-14.5%, replan if >7 days or >10%). FIU-IND red flags are shared with REs, not public in this form. |
| `FIU-IND-RFI-BA-02` | Banking Indicator — Staggered Delayed Consolidation (14-30 Days) | `LIKELY_INVENTED` | Specific number in the indicator title; matches the synthetic data generator (generator_v2: consolidation 8-26 days, fee 1-14.5%, replan if >7 days or >10%). FIU-IND red flags are shared with REs, not public in this form. |
| `PMLR-2005-R7-P05` | Rule 7 & Rule 8 (No Tipping Off During Information Requests) | `WRONG_REF` | The PML Rules do not cover tipping off; see RBI MD Para 49 / 11A and FATF R21. |
| `RBI-KYC-2016-P04-P01` | Chapter II, Para 4 (KYC Policy Four Elements) | `WRONG_REF` | Four elements are Para 5 (Ch II); Para 4 is the Board-approved policy. |
| `RBI-KYC-2016-P10-P01` | Chapter IV, Para 10 (Customer Acceptance Policy Controls) | `WRONG_REF` | CAP is Chapter III (Paras 9-11A); Para 10 is right, chapter is wrong. |
| `RBI-KYC-2016-P10-P02` | Chapter IV, Para 10 (Preventing Mule Account Exploitation) | `WRONG_REF` | Money mules: Para 59 (Ch X). |
| `RBI-KYC-2016-P70-P03` | Chapter IX (Robust Alert Management & Avoiding Mechanical Closure) | `WRONG_REF` | Robust software alerts is Para 50 (Ch VIII); "mechanical closure" is gloss. |
| `RBI-KYC-2016-P70-P02` | Chapter IX, Para 70 (No Account Restrictions Solely Due to STR Filing) | `WRONG_REF` | No-restriction-on-STR is Para 49 (Ch VIII). |
| `RBI-KYC-2016-P70-P01` | Chapter IX, Para 70 (Prohibition on Tipping Off & Confidentiality) | `WRONG_REF` | Tipping off / confidentiality is Para 49 (Ch VIII) and Para 11A; Para 70 is hiring and training. |
| `RBI-KYC-2016-P38-P04` | Chapter V, Para 38 (Geographic & Cross-Border Counterparty Risk) | `WRONG_REF` | Geography as a risk factor: Para 12; high-risk jurisdictions: Para 54. |
| `RBI-KYC-2016-P38-P01` | Chapter V, Para 38 (Low, Medium, and High Risk Categorization) | `WRONG_REF` | Risk categorisation is Chapter IV, Para 12; Para 38 is periodic updation. |
| `RBI-KYC-2016-P38-P02` | Chapter V, Para 38 (Periodic Risk Review & High-Risk Triggers) | `WRONG_REF` | Risk review is Para 12; Para 38 is updation of KYC. |
| `RBI-KYC-2016-P38-P05` | Chapter V, Para 38 (Risk Categorization of Trusts, Charities & Intermediaries) | `WRONG_REF` | Risk categorisation is Para 12. |
| `RBI-KYC-2016-P56-P01` | Chapter VI & X, Para 56 (NPO & Charitable Trust Monitoring) | `WRONG_REF` | Para 56 is CKYCR. NPOs: Para 46A (DARPAN), trusts Para 32. |
| `RBI-KYC-2016-P13-P02` | Chapter VI, Para 13 & 16 (Beneficial Owner Identification in Layered Entities) | `WRONG_REF` | Beneficial owners: Para 34 (Part IV) and PML Rule 9(3). |
| `RBI-KYC-2016-P13-P01` | Chapter VI, Para 13 (CDD Trigger Thresholds) | `WRONG_REF` | Para 13 is Chapter V (CIP: cases requiring identification). |
| `RBI-KYC-2016-P16-P02` | Chapter VI, Para 16 & Part III (Legal Entity & Proprietorship CDD) | `WRONG_REF` | Entity CDD is Part III, Paras 27-33B, not Para 16. |
| `RBI-KYC-2016-P35-P03` | Chapter VI, Para 35 (Non-Face-to-Face & High-Risk Channel EDD) | `WRONG_REF` | EDD for non-face-to-face onboarding is Para 40. |
| `RBI-KYC-2016-P46-P04` | Chapter VI, Para 46 (Account Restrictions on Persistent KYC Non-Compliance) | `WRONG_REF` | Restrictions for non-updation sit with Para 38. |
| `RBI-KYC-2016-P46-P02` | Chapter VI, Para 46 (Expired / Minimal KYC & High-Value Transfers) | `WRONG_REF` | Updation is Para 38; high-value link looks like gloss. |
| `RBI-KYC-2016-P46-P01` | Chapter VI, Para 46 (Periodic Updation Cycles: 2 / 8 / 10 Years) | `WRONG_REF` | Periodic updation is Para 38; Para 46 is record management (Ch VII). Check the 2/8/10-year cycle against Para 38. |
| `RBI-KYC-2016-P46-P03` | Chapter VI, Para 46 (Reactivation of Dormant / Inoperative Accounts) | `WRONG_REF` | Para 46 is record management; check Para 38 and RBI inoperative-account instructions. |

The remaining 114 passages (FIU-IND, `CHECK`, `REF_OK`) are listed in the CSV, sorted the same way.

## Re-run 2026-12-05 10:57 (after commit 917d90c)

- **The results are identical.** `indian_aml_corpus.jsonl` has not changed since 4 Dec 17:38. Commit `917d90c` changed retrieval (encoder trials, decomposition arms, RAGAS), not the passages. No review log exists yet, so 0 of 147 passages have a decision.
- **Rejecting a passage changes behaviour.** `apply_reviews` drops rejected passages from the index. Several flagged passages are among the most cited in the recorded runs (counted occurrences in `eval/cassettes` and `eval/baselines`):

  | Passage | Pre-check | Occurrences |
  |---|---|---:|
  | `FIU-IND-RFI-BA-04` (5–12% fee) | LIKELY_INVENTED | 664 |
  | `FIU-IND-RFI-BA-05` (4–5 hops) | LIKELY_INVENTED | 403 |
  | `RBI-KYC-2016-P35-P04` (commercial settlements) | NOT_FOUND | 316 |
  | `RBI-KYC-2016-P35-P06` (trade settlements) | NOT_FOUND | 294 |
  | `FIU-IND-RFI-BA-02` (14–30 days) | LIKELY_INVENTED | 231 |
  | `RBI-KYC-2016-P56-P02` (benign charity pools) | NOT_FOUND | 85 |
  | `RBI-KYC-2016-P38-P03` (single-attribute shortcuts) | NOT_FOUND | 62 |

  RAG_REVIEW §11 found that a `close_benign` worksheet needs a commercial-verification clause in the top results. Rejecting P35-P04 and P35-P06 outright is therefore likely to push benign cases to `request_info`. **One option (the reviewer's decision):** move that guidance into internal SOP passages (`source_type: internal`, attributed honestly), then reject the regulatory versions, rebuild, re-record the cassettes, and log the before/after accuracy in `docs/experiment_log.md`.
