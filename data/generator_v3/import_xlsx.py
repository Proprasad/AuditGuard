"""
Golden dataset v3 (scatter-gather) importer: handover workbooks -> repository case JSON.

The v3 cases were generated outside the repo from Kaggle IBM AMLworld SCATTER-GATHER attempts
(`data/golden_v3_sg_generator/`, seed 20261130). That generator needs the Kaggle pattern file, which is not in the
repository, so the two handover workbooks are the source of truth and this module converts them:

  * `AuditGuard_golden_v3_SG_Master_Handover.xlsx` (tabs 02 cases, 03 KYC/registry, 04 ledger) -> case JSON
  * `AuditGuard_golden_v3_SG_Fraudulent_vs_Legitimate.xlsx` -> cross-check only (labels and row counts must agree)

Output layout (same physical isolation as golden_v2):
  * `data/golden_v3_sg/dev/`             96 cases (seeded into the operational UI DB)
  * `eval/golden_v3_sg/held_out/`        192 cases (never seeded, never shown to agents with labels)
  * `eval/golden_v3_sg/challenge/`       32 cases
  * `data/golden_v3_sg/summary.json`     counts, label mix and SHA-256 digests

Each case keeps the golden_v2 schema, so every runner, metric and seeder reads it unchanged. v3 adds:
  * transactions: `currency` (booked ISO code) and, for foreign legs, `original_amount` + `fx_rate_to_inr`.
    `amount_inr` is always the INR equivalent and is the only amount used for arithmetic.
  * kyc_profiles: `country`, `bank_name`, `ifsc`.
  * `provenance`: Kaggle attempt and variant metadata (label-adjacent, redacted before agent access).
  * `gold_pattern_tx_ids`: every pattern transaction (the workbook's `Is_Pattern_Tx` flag is never put on a
    transaction row, because agents see transaction rows).

Usage: `python -m data.generator_v3.import_xlsx [--master PATH] [--labeled PATH]`
The workbooks hold held-out labels: keep them out of git (`data/*.xlsx` is gitignored).
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATASET_VERSION = "golden_v3_sg"
GENERATOR_SEED = 20261130
DEFAULT_MASTER = ROOT / "data" / "AuditGuard_golden_v3_SG_Master_Handover.xlsx"
DEFAULT_LABELED = ROOT / "data" / "AuditGuard_golden_v3_SG_Fraudulent_vs_Legitimate.xlsx"
SPLIT_DIRS: dict[str, Path] = {
    "dev": ROOT / "data" / "golden_v3_sg" / "dev",
    "held_out": ROOT / "eval" / "golden_v3_sg" / "held_out",
    "challenge": ROOT / "eval" / "golden_v3_sg" / "challenge",
}
SUMMARY_PATH = ROOT / "data" / "golden_v3_sg" / "summary.json"

CENT = Decimal("0.01")
MICRO = Decimal("0.000001")
# Same cost matrix as golden_v2 (false close is the costly error).
SEVERITY_COST = {"false_close": 10, "false_escalate": 1, "false_request_info": 2}
# golden_v2 convention: root KYC + the first 12 pattern transactions (+ root registry when registered).
MAX_GOLD_TX_EVIDENCE = 12
DISPOSITIONS = ("escalate_str", "close_benign", "request_info")

# Variant -> adversarial tags (descriptive only; nothing scores on them).
ADVERSARIAL_TAGS: dict[str, tuple[str, ...]] = {
    "layering.fee_skim": ("fee_skim",),
    "layering.staggered": ("staggered_window",),
    "layering.structuring_10l": ("structuring_threshold",),
    "layering_benign_cover.decoy_memos": ("decoy_memo",),
    "layering_benign_cover.shell_valid_gst": ("decoy_memo", "new_registration_shell"),
    "cross_border_layering.fx_hops": ("cross_border_fx",),
    "pep_layering.domestic_pep": ("pep",),
    "benign_lookalike.high_velocity_registered": ("all_registered_intermediaries",),
    "benign_lookalike.forex_trade_settlement": ("benign_fx_trade",),
    "incomplete_data.registry_not_found": ("missing_registry",),
    "incomplete_data.missing_hop": ("withheld_hop",),
    "ambiguous.benign_root_unexplained_leg": ("unexplained_leg",),
    "sanctions.homonym_review": ("sanctions_homonym",),
    "ambiguous.fx_source_unverified": ("fx_source_unverified",),
}


class WorkbookFormatError(ValueError):
    """The handover workbook does not have the expected v3 layout or is internally inconsistent."""


# --------------------------------------------------------------------------- workbook reading


def _read_sheet(path: Path, title: str) -> list[dict[str, Any]]:
    from openpyxl import load_workbook  # local import: openpyxl is only needed to re-import the dataset

    wb = load_workbook(path, read_only=True, data_only=False)
    try:
        if title not in wb.sheetnames:
            raise WorkbookFormatError(f"{path.name}: missing sheet {title!r} (found {wb.sheetnames})")
        rows = wb[title].iter_rows(values_only=True)
        header = [str(h) for h in next(rows)]
        out: list[dict[str, Any]] = []
        for r in rows:
            if any(v is not None for v in r):
                if len(r) != len(header):
                    raise WorkbookFormatError(f"{path.name}/{title}: row width {len(r)} != header width {len(header)}")
                out.append(dict(zip(header, r, strict=True)))
        return out
    finally:
        wb.close()


def _require_columns(rows: Sequence[Mapping[str, Any]], columns: Iterable[str], sheet: str) -> None:
    if not rows:
        raise WorkbookFormatError(f"sheet {sheet} is empty")
    missing = [c for c in columns if c not in rows[0]]
    if missing:
        raise WorkbookFormatError(f"sheet {sheet} lacks columns {missing}")


def _flag(value: Any) -> bool:
    text = str(value).strip().upper()
    if text not in ("TRUE", "FALSE"):
        raise WorkbookFormatError(f"expected TRUE/FALSE, got {value!r}")
    return text == "TRUE"


def _dec(value: Any, quantum: Decimal = CENT) -> Decimal:
    """Workbook number -> exact Decimal. `repr(float)` is the shortest round-trip form, so no binary noise leaks in."""
    if value is None or isinstance(value, bool):
        raise WorkbookFormatError(f"expected a number, got {value!r}")
    return Decimal(repr(value) if isinstance(value, float) else str(value)).quantize(quantum, ROUND_HALF_UP)


def _rate(value: Any) -> Decimal:
    return Decimal(repr(value) if isinstance(value, float) else str(value)).normalize()


def _opt_str(value: Any) -> str | None:
    return None if value is None or str(value).strip() == "" else str(value).strip()


# --------------------------------------------------------------------------- per-record conversion


def _transaction(row: Mapping[str, Any]) -> dict[str, Any]:
    currency = str(row["Currency"])
    tx: dict[str, Any] = {
        "tx_id": str(row["Tx_ID"]),
        "timestamp": str(row["Timestamp_UTC"]),
        "sender_account": str(row["Sender_Account"]),
        "receiver_account": str(row["Receiver_Account"]),
        "amount_inr": str(_dec(row["Amount_INR"])),
        "channel": str(row["Payment_Channel"]),
        "memo": str(row["Memo_Text"] or ""),
        "currency": currency,
    }
    if currency != "INR":
        tx["original_amount"] = str(_dec(row["Original_Amount"], MICRO if currency == "BTC" else CENT))
        tx["fx_rate_to_inr"] = str(_rate(row["FX_Rate_To_INR"]))
    return tx


def _kyc_profile(row: Mapping[str, Any]) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "account_id": str(row["Account_ID"]),
        "customer_id": str(row["Customer_ID"]),
        "entity_name": str(row["Entity_Name"]),
        "entity_type": str(row["Entity_Type"]),
        "risk_category": str(row["KYC_Risk_Rating"]).lower(),
        "is_commercially_registered": _flag(row["Is_Commercially_Registered"]),
        "registry_type": _opt_str(row["Registry_Type"]),
        "pep_flag": _flag(row["PEP_Flag"]),
        "sanctions_flag": _flag(row["Sanctions_Flag"]),
        "kyc_notes": str(row["KYC_Notes"] or ""),
        "country": str(row["Country"]),
        "bank_name": str(row["Bank_Name"]),
        "ifsc": _opt_str(row["IFSC"]),
    }
    # Overseas counterparties carry no declared income or PAN: leave the keys out rather than invent values.
    if row["Declared_Annual_Income_INR"] is not None:
        profile["declared_annual_income_inr"] = str(_dec(row["Declared_Annual_Income_INR"]))
    if _opt_str(row["Synthetic_PAN"]):
        profile["pan"] = str(row["Synthetic_PAN"])
    return profile


def _registry_record(row: Mapping[str, Any]) -> dict[str, Any]:
    acc = str(row["Account_ID"])
    status = str(row["Registry_Status"])
    if not _flag(row["Is_Commercially_Registered"]):
        return {
            "evidence_id": f"REGISTRY-NONE-{acc}",
            "account_id": acc,
            "entity_name": str(row["Entity_Name"]),
            "is_registered": False,
            "registry_status": status,
        }
    return {
        "evidence_id": f"REGISTRY-{acc}",
        "account_id": acc,
        "entity_name": str(row["Entity_Name"]),
        "is_registered": status == "ACTIVE",
        "registry_type": str(row["Registry_Type"]),
        "registration_number": str(row["Registration_Number"]),
        "registry_status": status,
        "registered_since": str(row["Registered_Since"]),
    }


def _account_code(account_id: str) -> str:
    return account_id.rsplit("-", 1)[-1]


def _network_accounts(kyc_rows: Sequence[Mapping[str, Any]], root: str) -> list[str]:
    """Pattern accounts (every non-root, non-noise `NSxx` account), in role-code order like golden_v2."""
    order = {"IN": 0, "OR": 1, "DS": 2}
    accs = [str(k["Account_ID"]) for k in kyc_rows]
    net = [a for a in accs if a != root and not _account_code(a).startswith("NS")]
    return sorted(net, key=lambda a: (order.get(_account_code(a)[:2], 9), _account_code(a)))


def _gold_evidence(root: str, pattern_tx: Sequence[Mapping[str, Any]], registry: Mapping[str, Any]) -> list[str]:
    ordered = sorted(pattern_tx, key=lambda t: (str(t["Timestamp_UTC"]), str(t["Tx_ID"])))
    ev = [f"KYC-{root}", *[str(t["Tx_ID"]) for t in ordered[:MAX_GOLD_TX_EVIDENCE]]]
    root_reg = registry.get(root) or {}
    if root_reg.get("registry_status") == "ACTIVE":
        ev.append(str(root_reg["evidence_id"]))
    return ev


def _acceptable(value: Any) -> list[str]:
    out = [p.strip() for p in str(value).split(",") if p.strip()]
    bad = [p for p in out if p not in DISPOSITIONS]
    if bad:
        raise WorkbookFormatError(f"unknown dispositions {bad}")
    return out


def _check_case_rows(c: Mapping[str, Any], kyc: Sequence[Mapping[str, Any]], led: Sequence[Mapping[str, Any]]) -> None:
    cid = c["Case_ID"]
    if len(kyc) != int(c["Network_Account_Count"]):
        raise WorkbookFormatError(f"{cid}: {len(kyc)} KYC rows, Network_Account_Count={c['Network_Account_Count']}")
    if len(led) != int(c["Transaction_Count"]):
        raise WorkbookFormatError(f"{cid}: {len(led)} ledger rows, Transaction_Count={c['Transaction_Count']}")
    n_pat = sum(1 for t in led if _flag(t["Is_Pattern_Tx"]))
    if n_pat != int(c["Pattern_Tx_Count"]):
        raise WorkbookFormatError(f"{cid}: {n_pat} pattern rows, Pattern_Tx_Count={c['Pattern_Tx_Count']}")
    roots = [k for k in kyc if _flag(k["Is_Root_Account"])]
    if len(roots) != 1 or roots[0]["Account_ID"] != c["Root_Account"]:
        raise WorkbookFormatError(f"{cid}: root account mismatch")
    if _dec(c["Alert_Total_Amount_INR"]) != _dec(c["Gold_Outflow_INR"]):
        raise WorkbookFormatError(f"{cid}: Alert_Total_Amount_INR != Gold_Outflow_INR")
    known = {str(k["Account_ID"]) for k in kyc}
    for t in led:
        if t["Sender_Account"] not in known or t["Receiver_Account"] not in known:
            raise WorkbookFormatError(f"{cid}: {t['Tx_ID']} references an account without a KYC row")


def _check_outflow(c: Mapping[str, Any], pattern_tx: Sequence[Mapping[str, Any]]) -> None:
    """Gold outflow = pattern value leaving the root (or, if none leaves it, value reaching it) - as generated."""
    root = c["Root_Account"]
    out_root = sum((_dec(t["Amount_INR"]) for t in pattern_tx if t["Sender_Account"] == root), Decimal("0"))
    in_root = sum((_dec(t["Amount_INR"]) for t in pattern_tx if t["Receiver_Account"] == root), Decimal("0"))
    expected = out_root if out_root else in_root
    if expected != _dec(c["Gold_Outflow_INR"]):
        raise WorkbookFormatError(f"{c['Case_ID']}: Gold_Outflow_INR {c['Gold_Outflow_INR']} != recomputed {expected}")


def _fx_deviation(row: Mapping[str, Any]) -> Decimal:
    """|original x rate - amount_inr| for one ledger row (rounding and fee-skim residue only)."""
    implied = _rate(row["Original_Amount"]) * _rate(row["FX_Rate_To_INR"])
    return abs(implied - _dec(row["Amount_INR"]))


def build_case(
    c: Mapping[str, Any],
    kyc_rows: Sequence[Mapping[str, Any]],
    ledger_rows: Sequence[Mapping[str, Any]],
    dev_subvariants: frozenset[str],
) -> dict[str, Any]:
    """One `02_Alerts_Cases_Master` row (+ its KYC and ledger rows) -> golden_v2-compatible case dict."""
    _check_case_rows(c, kyc_rows, ledger_rows)
    pattern_tx = [t for t in ledger_rows if _flag(t["Is_Pattern_Tx"])]
    _check_outflow(c, pattern_tx)
    split = str(c["Split"])
    root = str(c["Root_Account"])
    family = str(c["Family_Subvariant"])
    disposition = str(c["Gold_Disposition"])
    if disposition not in DISPOSITIONS:
        raise WorkbookFormatError(f"{c['Case_ID']}: unknown Gold_Disposition {disposition!r}")
    registry = {str(k["Account_ID"]): _registry_record(k) for k in kyc_rows}
    transactions = sorted((_transaction(t) for t in ledger_rows), key=lambda t: (t["timestamp"], t["tx_id"]))
    return {
        "dataset_version": DATASET_VERSION,
        "case_id": str(c["Case_ID"]),
        "alert_id": str(c["Alert_ID"]),
        "rule_name": str(c["Rule_Triggered"]),
        "family": family,
        "family_group": str(c["Family_Group"]),
        "category": family,
        "held_out_only_variant": family not in dev_subvariants,
        "variant_seed": int(c["Source_Kaggle_Attempt_Index"]),
        "split": split,
        "is_held_out": split != "dev",
        "expected_disposition": disposition,
        "gold_disposition": disposition,
        "acceptable_dispositions": _acceptable(c["Acceptable_Dispositions"]),
        "expected_replan_required": _flag(c["Expected_Replan_Required"]),
        "severity_cost": dict(SEVERITY_COST),
        "gold_evidence_ids": _gold_evidence(root, pattern_tx, registry),
        "gold_pattern_tx_ids": sorted(str(t["Tx_ID"]) for t in pattern_tx),
        "gold_calc": {
            "outflow": str(_dec(c["Gold_Outflow_INR"])),
            "consolidated": str(_dec(c["Gold_Consolidated_INR"])),
        },
        "difficulty": str(c["Difficulty"]),
        "adversarial": list(ADVERSARIAL_TAGS.get(family, ())),
        "annotator_ids": [],
        "description": f"Golden v3 SCATTER-GATHER {family} ({split}, difficulty={c['Difficulty']})",
        "provenance": {
            "source": "Kaggle IBM AMLworld SCATTER-GATHER attempt",
            "source_kaggle_pattern": str(c["Source_Kaggle_Pattern"]),
            "source_kaggle_attempt_index": int(c["Source_Kaggle_Attempt_Index"]),
            "variant_description": str(c["Variant_Description"]),
            "workbook_gold_evidence_count": int(c["Gold_Evidence_Count"]),
            "pattern_tx_count": len(pattern_tx),
            "has_foreign_currency": _flag(c["Has_Foreign_Currency"]),
            "currencies_present": [s.strip() for s in str(c["Currencies_Present"]).split(",")],
            "has_pep_flag": _flag(c["Has_PEP_Flag"]),
            "has_sanctions_flag": _flag(c["Has_Sanctions_Flag"]),
            "registered_entities_count": int(c["Registered_Entities_Count"]),
        },
        "triggered_at": str(c["Triggered_At_UTC"]),
        "root_account": root,
        "network_accounts": _network_accounts(kyc_rows, root),
        "total_amount_inr": str(_dec(c["Alert_Total_Amount_INR"])),
        "transactions": transactions,
        "kyc_profiles": {str(k["Account_ID"]): _kyc_profile(k) for k in kyc_rows},
        "registry_records": registry,
    }


# --------------------------------------------------------------------------- workbook-level conversion

CASE_COLUMNS = (
    "Split", "Case_ID", "Alert_ID", "Rule_Triggered", "Family_Group", "Family_Subvariant", "Difficulty",
    "Root_Account", "Network_Account_Count", "Transaction_Count", "Alert_Total_Amount_INR", "Gold_Outflow_INR",
    "Gold_Consolidated_INR", "Has_PEP_Flag", "Has_Sanctions_Flag", "Registered_Entities_Count",
    "Expected_Replan_Required", "Gold_Disposition", "Acceptable_Dispositions", "Gold_Evidence_Count",
    "Triggered_At_UTC", "Source_Kaggle_Pattern", "Source_Kaggle_Attempt_Index", "Has_Foreign_Currency",
    "Currencies_Present", "Pattern_Tx_Count", "Variant_Description",
)  # fmt: skip
KYC_COLUMNS = (
    "Case_ID", "Account_ID", "Is_Root_Account", "Customer_ID", "Entity_Name", "Entity_Type", "KYC_Risk_Rating",
    "Declared_Annual_Income_INR", "PEP_Flag", "Sanctions_Flag", "Is_Commercially_Registered", "Registry_Type",
    "Registration_Number", "Registry_Status", "Registered_Since", "Synthetic_PAN", "KYC_Notes", "Country",
    "Bank_Name", "IFSC",
)  # fmt: skip
TX_COLUMNS = (
    "Case_ID", "Tx_ID", "Timestamp_UTC", "Sender_Account", "Receiver_Account", "Amount_INR", "Currency",
    "Payment_Channel", "Memo_Text", "Original_Amount", "FX_Rate_To_INR", "Is_Pattern_Tx",
)  # fmt: skip


def load_master(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    cases = _read_sheet(path, "02_Alerts_Cases_Master")
    kyc = _read_sheet(path, "03_KYC_Customers_Registry")
    ledger = _read_sheet(path, "04_Transactions_Ledger")
    _require_columns(cases, CASE_COLUMNS, "02_Alerts_Cases_Master")
    _require_columns(kyc, KYC_COLUMNS, "03_KYC_Customers_Registry")
    _require_columns(ledger, TX_COLUMNS, "04_Transactions_Ledger")
    return cases, kyc, ledger


def convert(
    cases: Sequence[Mapping[str, Any]], kyc: Sequence[Mapping[str, Any]], ledger: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    unknown = {str(c["Split"]) for c in cases} - set(SPLIT_DIRS)
    if unknown:
        raise WorkbookFormatError(f"unknown splits {sorted(unknown)}")
    if len({c["Case_ID"] for c in cases}) != len(cases):
        raise WorkbookFormatError("duplicate Case_ID rows")
    kyc_by: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    led_by: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for k in kyc:
        kyc_by[str(k["Case_ID"])].append(k)
    for t in ledger:
        led_by[str(t["Case_ID"])].append(t)
    orphans = (set(kyc_by) | set(led_by)) - {str(c["Case_ID"]) for c in cases}
    if orphans:
        raise WorkbookFormatError(f"KYC/ledger rows for unknown cases: {sorted(orphans)[:5]}")
    dev_subvariants = frozenset(str(c["Family_Subvariant"]) for c in cases if c["Split"] == "dev")
    return [build_case(c, kyc_by[str(c["Case_ID"])], led_by[str(c["Case_ID"])], dev_subvariants) for c in cases]


def cross_check_labeled(path: Path, cases: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The Fraudulent-vs-Legitimate workbook must be the binary view of the master (request_info excluded)."""
    by_id = {c["case_id"]: c for c in cases}
    labeled_cases = _read_sheet(path, "02_Cases_Alerts_Labeled")
    labeled_tx = _read_sheet(path, "01_Transactions_Labeled")
    expected = {cid for cid, c in by_id.items() if c["gold_disposition"] != "request_info"}
    seen = {str(r["Case_ID"]) for r in labeled_cases}
    if seen != expected:
        raise WorkbookFormatError(f"labeled workbook case set differs from master ({len(seen)} vs {len(expected)})")
    for r in labeled_cases:
        case = by_id[str(r["Case_ID"])]
        want = 1 if case["gold_disposition"] == "escalate_str" else 0
        if int(r["Is_Fraudulent"]) != want or r["Project_Gold_Disposition"] != case["gold_disposition"]:
            raise WorkbookFormatError(f"{r['Case_ID']}: label disagrees with master")
    tx_counts = Counter(str(r["Case_ID"]) for r in labeled_tx)
    for cid in expected:
        if tx_counts[cid] != len(by_id[cid]["transactions"]):
            raise WorkbookFormatError(f"{cid}: labeled workbook has {tx_counts[cid]} tx rows")
    return {"labeled_cases": len(labeled_cases), "labeled_transactions": len(labeled_tx)}


# --------------------------------------------------------------------------- output


def _dump(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_cases(cases: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Rewrite the three split folders atomically per folder; returns the SHA-256 of each folder's contents."""
    digests: dict[str, str] = {}
    for split, folder in SPLIT_DIRS.items():
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        h = hashlib.sha256()
        for case in sorted((c for c in cases if c["split"] == split), key=lambda c: c["case_id"]):
            text = _dump(case)
            (folder / f"{case['case_id']}.json").write_text(text, encoding="utf-8", newline="\n")
            h.update(text.encode("utf-8"))
        digests[split] = h.hexdigest()
    return digests


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(
    cases: Sequence[Mapping[str, Any]], ledger: Sequence[Mapping[str, Any]], master: Path, digests: Mapping[str, str]
) -> dict[str, Any]:
    by_split: dict[str, Counter[str]] = defaultdict(Counter)
    for c in cases:
        by_split[c["split"]][c["gold_disposition"]] += 1
    foreign = [t for t in ledger if t["Currency"] != "INR"]
    max_dev = max((_fx_deviation(t) for t in foreign), default=Decimal("0"))
    return {
        "dataset_version": DATASET_VERSION,
        "generator_seed": GENERATOR_SEED,
        "source": "Kaggle IBM AMLworld SCATTER-GATHER attempts (one distinct attempt per case)",
        "source_workbook": master.name,
        "source_workbook_sha256": _sha256_file(master),
        "currency": "INR (foreign legs keep their booked currency; amount_inr is the INR equivalent)",
        "counts": {**{s: sum(by_split[s].values()) for s in SPLIT_DIRS}, "total": len(cases)},
        "dispositions": {s: dict(sorted(by_split[s].items())) for s in SPLIT_DIRS},
        "directories": {s: _rel(d) for s, d in SPLIT_DIRS.items()},
        "foreign_currency_cases": sum(1 for c in cases if c["provenance"]["has_foreign_currency"]),
        "foreign_currency_ledger_rows": len(foreign),
        "max_fx_rounding_deviation_inr": str(max_dev.quantize(CENT)),
        "ledger_rows": len(ledger),
        "output_sha256": digests,
    }


def import_workbooks(master: Path = DEFAULT_MASTER, labeled: Path | None = DEFAULT_LABELED) -> dict[str, Any]:
    raw_cases, kyc, ledger = load_master(master)
    cases = convert(raw_cases, kyc, ledger)
    cross = cross_check_labeled(labeled, cases) if labeled is not None and labeled.exists() else {}
    digests = write_cases(cases)
    summary = {**summarize(cases, ledger, master, digests), "labeled_workbook_cross_check": cross}
    SUMMARY_PATH.write_text(_dump(summary), encoding="utf-8", newline="\n")
    return summary


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Import the golden_v3_sg handover workbooks into case JSON")
    parser.add_argument("--master", type=Path, default=DEFAULT_MASTER)
    parser.add_argument("--labeled", type=Path, default=DEFAULT_LABELED, help="cross-check workbook (optional)")
    args = parser.parse_args(argv)
    if not args.master.exists():
        raise SystemExit(f"master workbook not found: {args.master}")
    summary = import_workbooks(args.master, args.labeled)
    sys.stdout.write(_dump(summary))


if __name__ == "__main__":
    main()
