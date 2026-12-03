"""
Operational database seeder (`data/golden_v3_sg/dev/` + legacy `data/synthetic/dev/` + `data/synthetic/showcase/`).

Extracted from `src/db/database.py` so persistence DDL/connection management and synthetic fixture seeding stay
cleanly separated. Never reads `eval/held_out/` (enforcing strict held-out physical and DB isolation).
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from src.core.canonical import loads_json, to_money

# Evaluation splits that must never reach the runtime DB, memory or lessons.
_EVAL_SPLITS = ("held_out", "challenge", "coverage_expansion", "fresh_holdout")

DEFAULT_SEED_INCOME = Decimal("500000.00")
_BANKS = ("BNK-HDFC", "BNK-ICIC", "BNK-SBIN", "BNK-AXIS")
_CHANNELS = ("IMPS", "NEFT", "RTGS", "UPI", "SWIFT", "VDA_EXCHANGE")
_ROOT_DIR = Path(__file__).resolve().parents[2]
# Primary dev split first (golden_v3_sg), then the legacy v1 dev fixtures that tests and the live E2E script use.
DEV_FIXTURE_DIRS = (_ROOT_DIR / "data" / "golden_v3_sg" / "dev", _ROOT_DIR / "data" / "synthetic" / "dev")
SHOWCASE_DIR = _ROOT_DIR / "data" / "synthetic" / "showcase"


def _money_str(value: Any) -> str:
    return str(to_money(str(value) if isinstance(value, float) else value))


def _collect_accounts(case: dict[str, Any]) -> list[str]:
    root_acc = str(case["root_account"])
    net_accs = list(case.get("network_accounts", []))
    txs = case.get("transactions", [])
    ordered: list[str] = []
    for acc in [root_acc, *net_accs, *[t["sender_account"] for t in txs], *[t["receiver_account"] for t in txs]]:
        if acc and acc not in ordered:
            ordered.append(str(acc))
    return ordered


def _assert_not_eval_case(case: dict[str, Any]) -> None:
    if case.get("is_held_out") or str(case.get("split", "")) in _EVAL_SPLITS:
        raise PermissionError(
            f"Refusing to load evaluation split case {case.get('case_id') or case.get('alert_id')} into runtime DB"
        )


_REGISTRY_TYPES = ("MARKETPLACE", "EMPLOYER", "NGO_80G", "CHIT_FUND", "MERCHANT", "IEC_EXPORTER")
_REGISTRY_STATUSES = ("ACTIVE", "SUSPENDED", "REVOKED")


def _upsert_registry(conn: Any, acc_id: str, cust_id: str, kyc: dict[str, Any], reg_rec: dict[str, Any]) -> None:
    """Registry row from the case's `registry_records` entry when present, else the KYC registration flag."""
    if not (bool(reg_rec.get("is_registered")) or bool(kyc.get("is_commercially_registered"))):
        return
    reg_type = str(reg_rec.get("registry_type") or kyc.get("registry_type") or "MERCHANT").upper()
    if reg_type not in _REGISTRY_TYPES:  # GST and unknown labels file as MERCHANT
        reg_type = "MERCHANT"
    status = str(reg_rec.get("registry_status") or "ACTIVE").upper()
    conn.execute(
        "INSERT OR REPLACE INTO commercial_registry "
        "(registry_id, customer_id, entity_type, registration_number, status, registered_since) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            f"REG-{acc_id}",
            cust_id,
            reg_type,
            str(reg_rec.get("registration_number") or f"SYNTH-REG-{acc_id}"),
            status if status in _REGISTRY_STATUSES else "ACTIVE",
            str(reg_rec.get("registered_since") or "2022-04-01"),
        ),
    )


def _bank_id(conn: Any, idx: int, kyc: dict[str, Any]) -> str:
    """The account's real bank when the KYC row names one (golden_v3_sg), else a rotating synthetic bank."""
    name = str(kyc.get("bank_name") or "").strip()
    if not name:
        return _BANKS[idx % len(_BANKS)]
    ifsc = str(kyc.get("ifsc") or "").strip().upper()
    if ifsc:
        bank_id, prefix = f"BNK-IN-{ifsc[:4]}", ifsc[:5]  # own namespace: BNK-HDFC etc. are the synthetic banks
    else:  # overseas correspondent bank: no IFSC
        bank_id, prefix = f"BNK-XB-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:8].upper()}", ""
    conn.execute(
        "INSERT OR IGNORE INTO banks (bank_id, bank_name, ifsc_prefix) VALUES (?, ?, ?)", (bank_id, name, prefix)
    )
    return bank_id


def _upsert_account_and_kyc(
    conn: Any, idx: int, acc_id: str, kyc: dict[str, Any], reg_rec: Optional[dict[str, Any]] = None
) -> None:
    cust_id = str(kyc.get("customer_id") or f"CUST-{acc_id}")
    pan_raw = str(kyc.get("pan") or f"SYNTH-{acc_id}")
    pan_hash = hashlib.sha256(pan_raw.encode("utf-8")).hexdigest()
    owner = conn.execute("SELECT customer_id FROM customers WHERE synthetic_pan_hash = ?", (pan_hash,)).fetchone()
    if owner is not None and str(owner[0]) != cust_id:
        # Two synthetic customers share one PAN in the seed data. `synthetic_pan_hash` is UNIQUE: SQLite's
        # INSERT OR REPLACE used to delete the other customer silently, and Postgres refused the insert.
        # Keep both customers with a per-customer hash instead.
        pan_hash = hashlib.sha256(f"{pan_raw}|{cust_id}".encode("utf-8")).hexdigest()
    risk = str(kyc.get("risk_category", "MEDIUM")).upper()
    if risk not in ("LOW", "MEDIUM", "HIGH"):
        risk = "MEDIUM"
    income = _money_str(kyc.get("declared_annual_income_inr", DEFAULT_SEED_INCOME))
    entity_type_raw = str(kyc.get("entity_type", "individual")).lower()
    occupation = str(kyc.get("occupation") or entity_type_raw)
    notes = str(kyc.get("kyc_notes", ""))

    conn.execute(
        "INSERT OR REPLACE INTO customers "
        "(customer_id, full_name, synthetic_pan_hash, kyc_tier, occupation, "
        "declared_annual_income_inr, risk_rating, onboarding_date, kyc_notes, pep_flag, sanctions_flag, country) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            cust_id,
            kyc.get("entity_name", f"Entity-{acc_id[-6:]}"),
            pan_hash,
            kyc.get("kyc_tier", "FULL"),
            occupation,
            income,
            risk,
            "2023-06-15",
            notes,
            1 if kyc.get("pep_flag") else 0,
            1 if kyc.get("sanctions_flag") else 0,
            str(kyc.get("country") or "IN").upper(),
        ),
    )
    acc_type = "CURRENT" if entity_type_raw in ("company", "trust", "ngo") else "SAVINGS"
    conn.execute(
        "INSERT OR REPLACE INTO accounts (account_id, bank_id, customer_id, account_type, status, opened_date) "
        "VALUES (?, ?, ?, ?, 'ACTIVE', '2023-06-15')",
        (acc_id, _bank_id(conn, idx, kyc), cust_id, acc_type),
    )
    _upsert_registry(conn, acc_id, cust_id, kyc, reg_rec or {})


def _insert_transaction(conn: Any, tx: dict[str, Any]) -> None:
    ch = str(tx.get("channel", "NEFT")).upper()
    if ch not in _CHANNELS:
        ch = "NEFT"
    currency = str(tx.get("currency") or "INR").upper()
    foreign = currency != "INR"
    conn.execute(
        "INSERT OR REPLACE INTO transactions "
        "(txn_id, from_account_id, to_account_id, amount_inr, txn_timestamp, channel, memo_text, "
        "currency, original_amount, fx_rate_to_inr) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx["tx_id"],
            tx["sender_account"],
            tx["receiver_account"],
            _money_str(tx["amount_inr"]),
            tx["timestamp"],
            ch,
            tx.get("memo") or tx.get("memo_text") or "",
            currency,
            str(tx["original_amount"]) if foreign and tx.get("original_amount") is not None else None,
            str(tx["fx_rate_to_inr"]) if foreign and tx.get("fx_rate_to_inr") is not None else None,
        ),
    )


def upsert_case_into_db(conn: Any, case: dict[str, Any]) -> None:
    """Insert a dev synthetic case's customers, accounts, registry rows, transactions, and alert (never eval splits)."""
    _assert_not_eval_case(case)
    kyc_map = case.get("kyc_profiles", {})
    raw_reg = case.get("registry_records")
    reg_map: dict[str, Any] = raw_reg if isinstance(raw_reg, dict) else {}
    for idx, acc_id in enumerate(_collect_accounts(case)):
        rec = reg_map.get(acc_id)
        _upsert_account_and_kyc(
            conn, idx, acc_id, dict(kyc_map.get(acc_id, {})), dict(rec) if isinstance(rec, dict) else None
        )

    for tx in case.get("transactions", []):
        _insert_transaction(conn, tx)

    conn.execute(
        "INSERT OR REPLACE INTO alerts "
        "(alert_id, seed_account_id, triggered_at, rule_triggered, initial_amount_inr, network_accounts_json, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'OPEN')",
        (
            case["alert_id"],
            case["root_account"],
            case["triggered_at"],
            case.get("rule_name", "SCATTER_GATHER"),
            _money_str(case["total_amount_inr"]),
            json.dumps(case.get("network_accounts", [])),
        ),
    )


def seed_from_directories(conn: Any, dev_dir: Optional[Path] = None, *, only_missing: bool = False) -> int:
    """
    Upsert every dev + showcase fixture (`DEV_FIXTURE_DIRS`, or only `dev_dir` when given); with `only_missing`, only
    those whose alert is not in the DB yet.
    """
    eval_root = (_ROOT_DIR / "eval").resolve()
    if dev_dir is not None and (dev_dir.resolve() == eval_root or eval_root in dev_dir.resolve().parents):
        raise PermissionError(f"Runtime seeder is forbidden from reading inside eval/: {dev_dir}")
    dirs = [*([dev_dir] if dev_dir is not None else DEV_FIXTURE_DIRS), SHOWCASE_DIR]
    present = (
        {str(r[0]) for r in conn.execute("SELECT alert_id FROM alerts").fetchall()} if only_missing else set()
    )
    count = 0
    for folder in dirs:
        if not folder.exists():
            continue
        for fp in sorted(folder.glob("*.json")):
            case = loads_json(fp.read_text(encoding="utf-8"))
            if case.get("is_held_out") or str(case.get("split", "")) in _EVAL_SPLITS:
                continue
            if str(case.get("alert_id", "")) in present:
                continue
            upsert_case_into_db(conn, case)
            count += 1
    return count
