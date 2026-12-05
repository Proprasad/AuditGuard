# Regulatory Corpus v2 — `[HUMAN]` Statutory Numbering Verification Checklist

- **Generated / Retrieved:** `2026-11-24`
- **Total Passages:** `167` (`147` regulatory, `20` internal SOPs)
- **Status:** `0` of `147` regulatory passages human-verified (review with `python -m src.cli corpus next`; decisions in `review_log.jsonl`)

> **Action Required (`[HUMAN]`):** Verify exact section, rule, clause, and paragraph numbering
> against official Gazette of India / India Code / RBI / FIU-IND / FATF originals before
> flipping `human_verified` to `true` for production compliance deployment.

| Statutory Source | Passages | Official Source URL | Sample Refs | Status |
|---|---:|---|---|---|
| Prevention of Money-Laundering Act, 2002 | 21 | https://www.indiacode.nic.in/handle/123456789/2036 | Section 3, Section 3 Explanation, Section 3 & Section 2 | `[ ] PENDING` |
| Prevention of Money-Laundering (Maintenance of Records) Rules, 2005 | 38 | https://fiuindia.gov.in/files/AML_Legislation/notification.html | Rule 2, Rule 3 | `[ ] PENDING` |
| RBI Master Direction — Know Your Customer (KYC) Direction, 2016 (updated 2024) | 42 | https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566 | Chapter II, Para 4, Chapter IV, Para 10, Chapter VI, Para 13, Chapter VI, Para 16 | `[ ] PENDING` |
| RBI Guidelines on Regulation of Payment Aggregators and Payment Gateways, 2020 | 5 | https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=11822 | Clause 8, Clause 8.9, Clause 7 | `[ ] PENDING` |
| Chit Funds Act, 1982 | 4 | https://www.indiacode.nic.in/handle/123456789/1797 | Section 4, Section 4 & Section 20, Section 4 & Section 12 | `[ ] PENDING` |
| FATF Recommendations (International Standards on Combating ML/TF) | 17 | https://www.fatf-gafi.org/en/publications/Fatfrecommendations/Fatf-recommendations.html | Recommendation 10, Recommendation 11, Recommendation 12 | `[ ] PENDING` |
| FIU-IND Alert Indicators / Red Flag Indicators for Banking Sector | 20 | https://fiuindia.gov.in/ | Banking Indicator — Rapid Pass-Through & Scatter-Gather Layering, Banking Indicator — Staggered Delayed Consolidation, Banking Indicator — Structuring / Smurfing Below INR 10 Lakh Threshold, Banking Indicator — Intermediary Mule Fee Skimming | `[ ] PENDING` |

## Source link notes

- PMLA 2002 (India Code handle 2036), RBI KYC Master Direction (id=11566; RBI now shows it updated as on 14 Aug 2025) and RBI PA/PG Guidelines 2020 (Id=11822) resolve to the named documents.
- FATF Recommendations: the canonical FATF page; it serves a bot challenge to scripted clients, so open it in a browser.
- Chit Funds Act, 1982: corrected to India Code handle 1797 (Act No. 40 of 1982); handle 1798 was another record.
- PML (Maintenance of Records) Rules, 2005: corrected to FIU-IND's Rules page (per-rule anchors, links the Rules PDF); the earlier files/Act_and_Rules/PML_Rules_2005.pdf path did not exist.
- FIU-IND banking Red Flag Indicators: FIU-IND issues these to reporting entities and no public copy was found; the earlier files/Compliance_and_Reporting/Alert_Indicators.pdf path did not exist. The 20 FIU-IND-RFI-BA passages are paraphrases linked to the FIU-IND home page until a reviewer supplies the issued document.
