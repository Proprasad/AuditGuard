# golden_v3_sg generator (scatter-gather only)

Rebuilds the two AuditGuard golden_v3_sg workbooks from the Kaggle IBM AMLworld pattern file. Deterministic (seed 20261130).

```bash
python parse_ibm.py <path>/Patterns.txt   # writes ibm_attempts.json (all patterns; the generator keeps SCATTER-GATHER only)
python gen_sg.py                          # writes sg.json (cases, KYC with Indian banks, ledger)
python build_xlsx_sg.py                   # writes out_sg/*.xlsx
```

build_xlsx_sg.py also reads lib.json and sg_stats.json (pattern statistics). Edit the /home/claude/ds paths at the top of the scripts for your machine. FX rates are fixed illustrative values (FX dict in gen_sg.py, sheet 07). Bank weights are in IN_BANKS.
