# Reflexion lesson review brief: for Prasad Pawar (role 3)

Prepared 2026-12-05 from `config/reflexion_playbook.json`. **This brief makes no decision.** Each lesson needs your `accept`, `reject` or `edit`, with your name and reason. Then freeze the playbook under your name. Log how long the review takes: E3 reports it as part of the lesson cost.

## Current state

| Lesson | Status in file | Approved by | Problem the audit found |
| --- | --- | --- | --- |
| `LES-22267B` | approved | script (`build_frozen_playbook.py`), no person | `observed_failure` names the gold disposition ("instead of escalate_str"), so the reflector saw dev labels (REMEDIATION_LOG, AG-03) |
| `LES-6B2801` | approved | script, no person | Same gold-label wording |
| `LES-9ADC37` | rejected | audit AG-03 | Derived from gold labels: keep it as the "rejected lesson with reason" evidence |
| `LES-REJ-001` | rejected | reviewer | Lexical shortcut that bypasses the registry check: also usable as evidence |

The source dev trace is **not linked**: `src/reflexion/loop.py` scrubs case IDs, so neither lesson can be traced back to a run. Say so in your reason, or regenerate the lessons from fresh dev traces (spec 19, Wave 3).

## LES-22267B: widen the time window

- **Trigger:** outbound scatter legs within 7 days, but no consolidation legs.
- **Rule:** expand `time_window_days` to 14–30 before concluding that no consolidation exists.

Points to weigh:

- **In bounds?** Yes. `config/models.yaml` allows `time_window_days` from 1 to 30 (default 7), so the pre-tool hook accepts it.
- **Observable at run time?** Yes. The number of scatter and consolidation legs comes from `find_candidate_fund_flows` output, not from labels.
- **Generalises?** Plausibly. Layering often consolidates after more than a week.
- **Risk:** a wider window finds more coincidental "consolidation" in busy benign accounts. That pushes toward escalation: watch the benign look-alike accuracy.
- **Text fix needed:** reword `observed_failure` so it does not name the gold disposition. For example: "concluded no consolidation using only a 7-day window".

## LES-6B2801: widen the amount tolerance

- **Trigger:** consolidated inflow is 5–12% lower than the distributed outflow.
- **Rule:** widen `amount_tolerance` to 0.15 and compute the exact Decimal retained-fee percentage.

Points to weigh:

- **In bounds?** Yes. The allowed range is 0.01 to 0.25 (default 0.10).
- **Observable?** Yes. It is the conservation ratio from `compute_flow_conservation`.
- **Generalises?** It matches mule networks that keep a 5–12% commission.
- **Risk:** legitimate merchant, payment-aggregator or wedding-vendor payouts also lose a few percent to fees. The internal SOPs on wedding payouts and benign look-alikes cover this, so the lesson could raise false escalations.
- **Text fix needed:** same gold-label wording as LES-22267B.

## Checks before you decide (dev split only)

1. `python -m src.cli lessons review LES-22267B` (and LES-6B2801) shows each lesson in full.
2. Optional evidence: run the dev slice with `playbook_on` and with `playbook_on_minus_<id>`, and compare accuracy on benign look-alikes. **Never on held-out.**

## Commands

```bash
python -m src.cli lessons edit LES-22267B --failure "concluded no consolidation from a 7-day window only" --reviewer "Prasad Pawar" --reason "..."   # if rewording
python -m src.cli lessons accept LES-22267B --reviewer "Prasad Pawar" --reason "..."
python -m src.cli lessons reject LES-6B2801 --reviewer "Prasad Pawar" --reason "..."
python -m src.cli lessons freeze --reviewer "Prasad Pawar"
```

The flags are taken from `src/cli_lessons.py`. Run `lessons edit --help` to see what `--reason` requires for an edit.
