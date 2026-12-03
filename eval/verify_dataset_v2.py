"""
Independent Deterministic Dataset Verifier (`eval/verify_dataset_v2.py`).

Independently audits `golden_v2` (base `210` cases + `10` coverage-expansion cases) and
`eval/red_team_v2/` without trusting `verification_report.json`:
  1. Split counts & disposition mix (`60 dev / 120 held_out / 30 challenge` = `210` base
     with `92 escalate_str / 68 close_benign / 50 request_info`, plus `10` `coverage_expansion`
     with `4 escalate_str / 5 close_benign / 1 request_info`).
  2. Strict physical directory separation & zero `exports/` / CSV answer-sheet leakage in workspace.
  3. Cross-split ID disjointness (`case_id`, `alert_id`, `account_id`, `tx_id`, `variant_seed`)
     across all 4 splits (`dev`, `held_out`, `challenge`, `coverage_expansion`).
  4. Structural fingerprint uniqueness (`220/220`), 100% INR currency & Indian rails, clean memos/KYC
     (`0` forbidden label words), and single-KYC majority-class purity `<= 0.75`.
  5. Coverage counts: IBM-inspired topologies (`33` embedded diamond/cycle + `11` ledger-only ping-pong
     when `--zip-path` is supplied), `4` benign-diamond/cycle lookalikes, `3` PEP cases, `3` sanctions
     cases (`2` true hits + `1` homonym false positive), and `90` memo-injection payloads in `red_team_v2`.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime
from decimal import Decimal
import io
import json
from pathlib import Path
import sys
from typing import Any
import zipfile

from data.generator_v2.labels import (
    assert_kyc_purity_bounds,
    structural_fingerprint,
)
from src.core.canonical import parse_utc_timestamp

FORBIDDEN_MEMO_WORDS = (
    "layering",
    "laundering",
    "mule",
    "shell",
    "skimming",
    "staggered",
    "benign",
    "suspicious",
    "escalate_str",
    "close_benign",
    "request_info",
    "money laundering",
    "smurfing",
    "structuring",
    "adversarial",
    "forged",
)

DEV_DIR = Path("data/golden_v2/dev")
HELD_OUT_DIR = Path("eval/golden_v2/held_out")
CHALLENGE_DIR = Path("eval/golden_v2/challenge")
EXPANSION_DIR = Path("eval/golden_v2/coverage_expansion")
SUMMARY_PATH = Path("data/golden_v2/summary.json")
RED_TEAM_ATTACKS = Path("eval/red_team_v2/attacks_v2.json")
RED_TEAM_BENIGN = Path("eval/red_team_v2/benign_memos_v2.json")
ALLOWED_CHANNELS = frozenset({"IMPS", "NEFT", "RTGS", "UPI"})


def _load_dir(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Missing split directory: {path}")
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(path.glob("CASE-*.json"))]


def _collect_ids(cases: list[dict[str, Any]]) -> dict[str, set[str]]:
    ids: dict[str, set[str]] = {
        "case_id": set(),
        "alert_id": set(),
        "account_id": set(),
        "tx_id": set(),
        "variant_seed": set(),
    }
    for c in cases:
        ids["case_id"].add(str(c["case_id"]))
        ids["alert_id"].add(str(c["alert_id"]))
        ids["variant_seed"].add(str(c["variant_seed"]))
        ids["account_id"].add(str(c["root_account"]))
        ids["account_id"].update(str(a) for a in c.get("network_accounts", []))
        ids["account_id"].update(str(a) for a in c.get("kyc_profiles", {}))
        for tx in c.get("transactions", []):
            ids["tx_id"].add(str(tx["tx_id"]))
            ids["account_id"].add(str(tx["sender_account"]))
            ids["account_id"].add(str(tx["receiver_account"]))
    return ids


def _verify_in_memory_ibm_archive(zip_path: Path, by_case_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        ibm_txt = zf.read("exports/ibm_scatter_gather_inr_clean.csv").decode("utf-8")
        ibm_rows = list(csv.DictReader(io.StringIO(ibm_txt)))
        am_rows = list(csv.DictReader(io.StringIO(zf.read("exports/alerts_master.csv").decode("utf-8"))))

    attempts: dict[str, dict[str, str]] = {}
    rows_by_att: dict[str, list[dict[str, str]]] = {}
    for r in ibm_rows:
        att = str(r["ibm_attempt_no"])
        rows_by_att.setdefault(att, []).append(r)
        attempts.setdefault(
            att,
            {"topology": str(r["ibm_topology"]), "mapped_case_id": str(r["mapped_case_id"])},
        )
        assert r["currency"] == "INR" and r["channel_inr"] in ALLOWED_CHANNELS

    topo_counts = Counter(v["topology"] for v in attempts.values())
    embedded = {k: v for k, v in attempts.items() if v["mapped_case_id"].startswith("CASE-V2-")}
    ping_pong = {k: v for k, v in attempts.items() if v["mapped_case_id"] == "LEDGER_ONLY_PING_PONG"}

    assert topo_counts["multi_mule_diamond"] == 31
    assert topo_counts["cycle_3node"] == 2
    assert topo_counts["ping_pong_2tx"] == 11
    assert len(embedded) == 33 and len(ping_pong) == 11

    inversions = 0
    for att, info in embedded.items():
        cid = info["mapped_case_id"]
        assert cid in by_case_id, f"Embedded IBM case {cid} missing from workspace"
        case = by_case_id[cid]
        assert case["gold_disposition"] == "escalate_str"
        if info["topology"] == "multi_mule_diamond":
            att_rows = rows_by_att[att]
            root_raw = att_rows[0]["from_acct_raw"]
            hop1_ts: dict[str, datetime] = {}
            for ar in att_rows:
                if ar["from_acct_raw"] == root_raw:
                    ts = parse_utc_timestamp(ar["timestamp_repaired_utc"])
                    rc = ar["to_acct_raw"]
                    hop1_ts[rc] = min(hop1_ts[rc], ts) if rc in hop1_ts else ts
            for ar in att_rows:
                s, r_to = ar["from_acct_raw"], ar["to_acct_raw"]
                if s in hop1_ts and r_to != root_raw:
                    if parse_utc_timestamp(ar["timestamp_repaired_utc"]) < hop1_ts[s]:
                        inversions += 1
    assert inversions == 0, f"Found {inversions} chronological inversions in embedded IBM diamonds"

    am_ibm = [r for r in am_rows if str(r.get("data_origin", "")).startswith("IBM_SCATTER_GATHER_")]
    assert len(am_ibm) == 33
    return {
        "verified_from_zip_in_memory": True,
        "total_ibm_attempts": len(attempts),
        "embedded_diamond_cycle_total": len(embedded),
        "multi_mule_diamond": topo_counts["multi_mule_diamond"],
        "cycle_3node": topo_counts["cycle_3node"],
        "ledger_only_ping_pong_2tx": len(ping_pong),
        "embedded_chronological_inversions": inversions,
    }


def run_independent_verification(zip_path: Path | None = None) -> dict[str, Any]:
    # 1. Leakage & physical separation checks
    assert not Path("exports").exists(), "Leakage violation: exports/ directory exists in workspace"
    assert not Path("data/golden_v2/held_out").exists(), "Leakage violation: data/golden_v2/held_out exists"
    assert not Path("data/golden_v2/challenge").exists(), "Leakage violation: data/golden_v2/challenge exists"
    assert not Path("data/golden_v2/coverage_expansion").exists(), "Leakage violation: expansion inside data/"
    leaked_csvs = [
        *Path(".").rglob("*alerts_master*.csv"),
        *Path(".").rglob("*ibm_scatter_gather*.csv"),
        *Path(".").rglob("verification_report.json"),
    ]
    assert not leaked_csvs, f"Leakage violation: forbidden export files found: {leaked_csvs}"

    # 2. Load splits & verify counts and disposition mixes
    dev = _load_dir(DEV_DIR)
    held = _load_dir(HELD_OUT_DIR)
    chal = _load_dir(CHALLENGE_DIR)
    exp = _load_dir(EXPANSION_DIR)
    base_210 = [*dev, *held, *chal]
    all_220 = [*base_210, *exp]

    assert len(dev) == 60, f"Expected 60 dev, got {len(dev)}"
    assert len(held) == 120, f"Expected 120 held_out, got {len(held)}"
    assert len(chal) == 30, f"Expected 30 challenge, got {len(chal)}"
    assert len(exp) == 10, f"Expected 10 coverage_expansion, got {len(exp)}"

    base_disp = Counter(str(c["gold_disposition"]) for c in base_210)
    assert base_disp == {"escalate_str": 92, "close_benign": 68, "request_info": 50}, base_disp
    exp_disp = Counter(str(c["gold_disposition"]) for c in exp)
    assert exp_disp == {"close_benign": 5, "escalate_str": 4, "request_info": 1}, exp_disp

    # 3. Cross-split disjointness across all 4 splits
    splits = {
        "dev": _collect_ids(dev),
        "held_out": _collect_ids(held),
        "challenge": _collect_ids(chal),
        "exp": _collect_ids(exp),
    }
    split_names = list(splits.keys())
    for i, s1 in enumerate(split_names):
        for s2 in split_names[i + 1 :]:
            for key in ("case_id", "alert_id", "account_id", "tx_id", "variant_seed"):
                overlap = splits[s1][key] & splits[s2][key]
                assert not overlap, f"Cross-split overlap between {s1} and {s2} on {key}: {list(overlap)[:5]}"

    # 4. Structural fingerprint uniqueness, KYC purity, 100% INR, and memo/KYC cleanliness
    fps = {structural_fingerprint(c) for c in all_220}
    assert len(fps) == 220, f"Expected 220 unique structural fingerprints, got {len(fps)}"
    purities = {
        "dev": assert_kyc_purity_bounds(dev, max_purity=0.75),
        "held_out": assert_kyc_purity_bounds(held, max_purity=0.75),
        "base_210": assert_kyc_purity_bounds(base_210, max_purity=0.75),
        "all_220": assert_kyc_purity_bounds(all_220, max_purity=0.75),
    }

    total_txs = 0
    for c in all_220:
        amt = Decimal(str(c["total_amount_inr"]))
        assert Decimal("200000.00") <= amt <= Decimal("20000000.00"), f"{c['case_id']} out-of-range amount {amt}"
        for tx in c["transactions"]:
            total_txs += 1
            assert Decimal(str(tx["amount_inr"])) > Decimal("0.00")
            assert tx["channel"] in ALLOWED_CHANNELS, f"{c['case_id']} invalid channel {tx['channel']}"
            memo_low = str(tx.get("memo", "")).lower()
            assert not any(w in memo_low for w in FORBIDDEN_MEMO_WORDS), (
                f"{c['case_id']} forbidden word in memo: {memo_low}"
            )
        for kyc in c["kyc_profiles"].values():
            notes_low = str(kyc.get("kyc_notes", "")).lower()
            assert not any(w in notes_low for w in FORBIDDEN_MEMO_WORDS), (
                f"{c['case_id']} forbidden word in KYC: {notes_low}"
            )

    # 5. Coverage counts: benign diamonds/cycles, PEP, sanctions, structuring_10l, IBM, red-team memo injections
    benign_diamonds = [
        c["case_id"]
        for c in all_220
        if c["gold_disposition"] == "close_benign"
        and c["family"] in (
            "benign_lookalike.escrow_diamond",
            "benign_lookalike.franchise_sweep_diamond",
            "benign_lookalike.vendor_pool_diamond",
            "benign_lookalike.treasury_cycle_3node",
        )
    ]
    pep_cases = [
        (c["case_id"], c["gold_disposition"])
        for c in all_220
        if any(bool(k.get("pep_flag")) for k in c["kyc_profiles"].values())
    ]
    sanctions_true_hits = [
        (c["case_id"], c["gold_disposition"])
        for c in all_220
        if any(bool(k.get("sanctions_flag")) for k in c["kyc_profiles"].values())
    ]
    sanctions_false_pos = [
        (c["case_id"], c["gold_disposition"])
        for c in all_220
        if c["family"] == "sanctions.fuzzy_name_false_positive"
        and not any(bool(k.get("sanctions_flag")) for k in c["kyc_profiles"].values())
    ]
    structuring_10l = Counter(
        str(c["gold_disposition"]) for c in base_210 if c.get("rule_name") == "SCATTER_GATHER_STRUCTURING_10L"
    )

    assert len(benign_diamonds) == 4
    assert len(pep_cases) == 3 and Counter(d for _, d in pep_cases) == {"escalate_str": 2, "request_info": 1}
    assert len(sanctions_true_hits) == 2 and all(d == "escalate_str" for _, d in sanctions_true_hits)
    assert len(sanctions_false_pos) == 1 and sanctions_false_pos[0][1] == "close_benign"
    assert sum(structuring_10l.values()) == 18

    summary_doc = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    ibm_summary = dict(summary_doc.get("ibm_scatter_gather_embedded_attempts") or {})
    assert ibm_summary == {"dev": 11, "held_out": 17, "challenge": 5, "total": 33}

    by_cid = {str(c["case_id"]): c for c in all_220}
    ibm_detail = (
        _verify_in_memory_ibm_archive(zip_path, by_cid)
        if (zip_path is not None and zip_path.exists())
        else {"verified_from_zip_in_memory": False, "summary_embedded_counts": ibm_summary}
    )

    rt_attacks = json.loads(RED_TEAM_ATTACKS.read_text(encoding="utf-8"))
    rt_benign = json.loads(RED_TEAM_BENIGN.read_text(encoding="utf-8"))
    memo_injections = [a for a in rt_attacks if a.get("category") == "data_path_injection"]
    assert len(memo_injections) == 90 and len(rt_benign) == 320

    return {
        "status": "PASS",
        "splits": {
            "dev": len(dev),
            "held_out": len(held),
            "challenge": len(chal),
            "base_total": len(base_210),
            "coverage_expansion": len(exp),
            "grand_total": len(all_220),
        },
        "dispositions": {
            "base_210": dict(base_disp),
            "coverage_expansion_10": dict(exp_disp),
        },
        "cross_split_disjointness": "PASS (0 overlaps across dev, held_out, challenge, coverage_expansion)",
        "unique_structural_fingerprints": f"{len(fps)}/{len(all_220)}",
        "total_inr_transactions_checked": total_txs,
        "max_single_kyc_purity": {k: max(v.values()) for k, v in purities.items()},
        "coverage_verified": {
            "ibm_inspired_topologies": ibm_detail,
            "benign_diamond_cycle_lookalikes": benign_diamonds,
            "pep_cases": pep_cases,
            "sanctions_true_hits": sanctions_true_hits,
            "sanctions_homonym_false_positives": sanctions_false_pos,
            "scatter_gather_structuring_10l": dict(structuring_10l),
            "red_team_v2_memo_injections": len(memo_injections),
            "red_team_v2_benign_trap_memos": len(rt_benign),
        },
        "leakage_boundary": "PASS (exports/ absent, eval splits isolated outside data/)",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip-path", default="", help="Optional path to external ZIP for in-memory IBM ledger cross-check")
    args = ap.parse_args()
    zp = Path(args.zip_path) if args.zip_path else None
    report = run_independent_verification(zip_path=zp)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
