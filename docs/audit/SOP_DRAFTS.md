# Draft SOP additions for the corpus review (2026-12-05)

For Chandramouli (role 2), as reviewer. **Nothing here is applied.** The corpus is unchanged until you approve the drafts and record the decisions.

## What this covers

The review pack flags 10 passages credited to RBI or FIU-IND that should not be:
- 7 that cite provisions that don't exist (`NOT_FOUND`);
- 3 whose numbers match the data generator (`LIKELY_INVENTED`).

Each one gets a replacement SOP that carries its guidance as AuditGuard's own procedure. The drafts are in `data/regulatory_corpus/sop_drafts.py` (`DRAFT_SOPS`, `REPLACES`). The build does not load that file.

| Rejected passage | Replaced by | Status of the SOP |
|---|---|---|
| `RBI-KYC-2016-P35-P04` commercial settlements | `SOP-SG-016` | new draft |
| `RBI-KYC-2016-P35-P06` wholesale and trade settlements | `SOP-SG-011` | new draft |
| `RBI-KYC-2016-P56-P02` charity pools vs layering | `SOP-SG-012` | new draft |
| `RBI-KYC-2016-P38-P03` risk tier is not a verdict | `SOP-SG-013` | new draft |
| `RBI-KYC-2016-P51-P02` sanctions near-name hits | `SOP-SG-014` | new draft |
| `FIU-IND-RFI-BA-04` intermediary fee skimming | `SOP-SG-015` | new draft, without the 5–12% band |
| `RBI-KYC-2016-P16-P03` corporate payroll | `SOP-SG-004` | existing, same guidance |
| `RBI-KYC-2016-P16-P04` wedding and social events | `SOP-SG-005` | existing, same guidance |
| `FIU-IND-RFI-BA-02` delayed consolidation | `SOP-SG-001` | existing: widen the time window |
| `FIU-IND-RFI-BA-05` multi-hop layering | `SOP-SG-001` | existing: deeper hops |

How the drafts were written:
- **No regulator credit.** Each draft ends with "AuditGuard investigative guidance, not regulatory text".
- **No generator numbers.** The fee band, day ranges and hop counts are gone. The graph engine takes its thresholds from `config/models.yaml`, not from passage text.
- **Same category as the passage it replaces.** The verifier checks citations by category, so closures can still cite the SOP.
- **Same wording where possible.** Retrieval matches words, so similar wording keeps the same searches finding the guidance.
- **Regulatory facts left to regulatory passages.** Two passages mixed in real rules: P38-P03 has the KYC refresh intervals, and P56-P02 has the PML Rules NPO reporting threshold. The drafts point to the regulatory passages instead of restating them. Check that those passages actually contain the facts.

## Measured effect (corpus swapped temporarily, then restored byte-for-byte)

> **Out of date (2026-12-05c):** these numbers were measured with the LSA dense arm. Retrieval is now MiniLM in Qdrant everywhere, with no keyless profile, so the measurements must be repeated on that pipeline before adoption.

**Deterministic decisions on the 96 golden_v3_sg dev cases**

| Mode | Keyless profile (evals) | Default profile (app) |
|---|---|---|
| C0 | 100% → 100% | 99.0% → **100%** |
| rule_engine | 100% → 100% | 97.9% → **100%** |

- There were no false closes.
- Every changed decision now matches the expected answer: 0019, 0054 and 0092 now close as they should, and 0012 moves to `request_info`, which is an acceptable answer for that case.
- **One revision was made, based on dev only.** P35-P04 was first mapped to the existing `SOP-SG-009`. That dropped default-profile C0 to 96.9%, because three benign cases no longer retrieved a commercial-verification passage. `SOP-SG-009` says the same thing in other words. Its wording therefore moved to the new `SOP-SG-016`.

**Retrieval benchmark** (`eval/retrieval_bench_v2.jsonl`). The 11 labels that point at the rejected passages were relabelled with `REPLACES`.

| Profile | R@5 | nDCG@5 | R@1 |
|---|---|---|---|
| default | 0.951 → 0.943 | 0.910 → 0.890 | 0.898 → 0.852 |
| keyless | 0.922 → 0.909 | 0.891 → 0.875 | 0.898 → 0.886 |

- **Why it drops:** the losses are queries written with the generator's numbers (Q-P045 "14 to 30 days", Q-M002 "8 percent", Q-P046 "5 to 12 percent", Q-P047 and Q-M015 "four to five hops"). They were phrased to match the invented text. The SOPs are deliberately not rewritten to win them back.
- **Every query still finds a correct passage** in its top 5: 87 of 88, as before.
- **No tuning against the benchmark:** the drafts were not revised in response to these results.
- **Harness bug found and fixed:** without `--pipeline-config`, `python -m eval.retrieval_eval` silently ignored `--bench` and `--output`. It now honours them, and refuses `--split`, which only applies to arms.

## To adopt (your decisions; the commands are templates)

1. Read each draft in `data/regulatory_corpus/sop_drafts.py` and edit the text if needed. Each must stay 100–300 words.
2. Add `*DRAFT_SOPS` to the list returned by `build_fiu_and_sop_passages()` in `data/regulatory_corpus/corpus_fiu_sop.py`, then run `python -m src.cli corpus rebuild`.
3. Record each rejection, with the official source you checked:

```bash
python -m src.cli corpus decide RBI-KYC-2016-P35-P04 --decision rejected \
  --reviewer "Chandramouli Godhandaraman" \
  --source-checked "https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=11566 (as of 14 Aug 2025)" \
  --reason "No such provision in RBI MD KYC; AuditGuard guidance" --replaced-by SOP-SG-016
# likewise for the other nine rows of the table (FIU-IND: --source-checked the FIU-IND red-flag source you hold,
# or state that no public copy exists)
```

4. Run `python -m src.cli corpus rebuild --ingest`, then relabel `eval/retrieval_bench_v2.jsonl` with the recorded replacements (`corpus_review.replacements()`). Disclose the relabelling.
5. Re-record the smoke and RAGAS cassettes (about $1.60 with GPT), and rebuild the baselines. Regenerate the held-out deterministic baseline once and record the change in `docs/preregistration.md`.

## Not covered here

- **The other 20 `WRONG_REF` passages:** use `corpus decide --decision corrected --clause-number ...`.
- **Guidance mixed into the remaining regulatory passages:** this applies to 102 of 147.
- **Numbers in `SOP-SG-001`:** it states the replanning bounds (14–30 days, 4–5 hops). It is labelled as AuditGuard policy, which is acceptable. Disclose that the bounds were calibrated on synthetic data.
