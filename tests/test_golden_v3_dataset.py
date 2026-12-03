"""
golden_v3_sg as the primary dataset (2026-12-01): imported from the handover workbooks by
`data/generator_v3/import_xlsx.py` (Kaggle IBM AMLworld SCATTER-GATHER attempts, INR with foreign-currency legs).

Covers: split layout and isolation, label redaction (provenance + pattern flags never reach agents), the FX ledger
fields end to end (case JSON -> seeder -> SQLite v5 schema -> bank-records -> graph-engine), the v4 -> v5 migration,
the PII-masking fix for large INR amounts, eval split routing, and (when the gitignored workbooks are present) a
byte-identical re-import.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from eval.run_eval import CHALLENGE_SLICE_FOR, DEV_SPLIT_FOR, SPLIT_DIRS, load_cases
from src.mcp_servers.bank_records import redact_case_for_agent

V3_DIRS = {
    "dev": Path("data/golden_v3_sg/dev"),
    "held_out": Path("eval/golden_v3_sg/held_out"),
    "challenge": Path("eval/golden_v3_sg/challenge"),
}
EXPECTED_DISPOSITIONS = {
    "dev": {"escalate_str": 40, "close_benign": 32, "request_info": 24},
    "held_out": {"escalate_str": 80, "close_benign": 64, "request_info": 48},
    "challenge": {"escalate_str": 16, "close_benign": 8, "request_info": 8},
}
ALLOWED_CHANNELS = {"IMPS", "NEFT", "RTGS", "UPI", "SWIFT", "VDA_EXCHANGE"}


def _load(split: str) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(V3_DIRS[split].glob("*.json"))]


@pytest.fixture(scope="module")
def v3_cases() -> dict[str, list[dict[str, Any]]]:
    return {split: _load(split) for split in V3_DIRS}


def _foreign_dev_case(v3_cases: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return next(c for c in v3_cases["dev"] if any(t["currency"] != "INR" for t in c["transactions"]))


# --------------------------------------------------------------------------- layout, labels, isolation


def test_split_counts_dispositions_and_physical_isolation(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    for split, cases in v3_cases.items():
        assert dict(Counter(c["gold_disposition"] for c in cases)) == EXPECTED_DISPOSITIONS[split]
        assert {c["split"] for c in cases} == {split}
        assert all(c["is_held_out"] == (split != "dev") for c in cases)
        assert {c["dataset_version"] for c in cases} == {"golden_v3_sg"}
    assert not Path("data/golden_v3_sg/held_out").exists() and not Path("data/golden_v3_sg/challenge").exists()
    assert not Path("eval/golden_v3_sg/dev").exists()


def test_ids_and_kaggle_attempts_are_disjoint_across_splits(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    seen: dict[str, set[str]] = {"case": set(), "alert": set(), "account": set(), "tx": set(), "attempt": set()}
    for cases in v3_cases.values():
        for c in cases:
            ids = {
                "case": {c["case_id"]},
                "alert": {c["alert_id"]},
                "account": set(c["kyc_profiles"]),
                "tx": {t["tx_id"] for t in c["transactions"]},
                "attempt": {str(c["provenance"]["source_kaggle_attempt_index"])},
            }
            for key, values in ids.items():
                assert not (seen[key] & values), f"{c['case_id']} reuses a {key} id"
                seen[key] |= values


def test_agents_never_see_labels_provenance_or_pattern_flags(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    case = v3_cases["held_out"][0]
    visible = redact_case_for_agent(case)
    for key in ("provenance", "gold_pattern_tx_ids", "gold_evidence_ids", "gold_disposition", "family", "split"):
        assert key not in visible
    text = json.dumps(visible)
    for leak in ("Is_Pattern_Tx", "is_pattern", "variant_description", "Kaggle", "escalate_str", "close_benign"):
        assert leak not in text
    tx_keys = {k for c in v3_cases["dev"] for t in c["transactions"] for k in t}
    assert tx_keys <= {"tx_id", "timestamp", "sender_account", "receiver_account", "amount_inr", "channel", "memo",
                       "currency", "original_amount", "fx_rate_to_inr"}


# --------------------------------------------------------------------------- ledger and gold arithmetic


def test_ledger_rows_are_canonical_and_fx_consistent(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    n_foreign = 0
    for cases in v3_cases.values():
        for c in cases:
            accounts = set(c["kyc_profiles"])
            for t in c["transactions"]:
                assert t["channel"] in ALLOWED_CHANNELS
                assert {t["sender_account"], t["receiver_account"]} <= accounts
                amount = Decimal(t["amount_inr"])
                assert amount > 0 and amount == amount.quantize(Decimal("0.01")) and t["amount_inr"] == str(amount)
                if t["currency"] == "INR":
                    assert "original_amount" not in t and t["channel"] not in ("SWIFT", "VDA_EXCHANGE")
                    continue
                n_foreign += 1
                assert t["channel"] in ("SWIFT", "VDA_EXCHANGE")
                implied = Decimal(t["original_amount"]) * Decimal(t["fx_rate_to_inr"])
                assert abs(implied - amount) <= Decimal("0.50"), (t["tx_id"], implied, amount)
    assert n_foreign == 989


def test_gold_outflow_matches_pattern_legs(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    for cases in v3_cases.values():
        for c in cases:
            pattern = set(c["gold_pattern_tx_ids"])
            legs = [t for t in c["transactions"] if t["tx_id"] in pattern]
            assert len(legs) == len(pattern) == c["provenance"]["pattern_tx_count"]
            root = c["root_account"]
            out_root = sum((Decimal(t["amount_inr"]) for t in legs if t["sender_account"] == root), Decimal("0"))
            in_root = sum((Decimal(t["amount_inr"]) for t in legs if t["receiver_account"] == root), Decimal("0"))
            assert Decimal(c["gold_calc"]["outflow"]) == (out_root or in_root) == Decimal(c["total_amount_inr"])
            assert c["gold_evidence_ids"][0] == f"KYC-{root}"
            assert set(c["gold_evidence_ids"][1:]) - {f"REGISTRY-{root}"} <= pattern
            if c["gold_disposition"] != "escalate_str":
                assert Decimal(c["gold_calc"]["consolidated"]) == 0


# --------------------------------------------------------------------------- runtime: seeder, DB, MCP tools


def test_dev_split_is_seeded_with_fx_legs_banks_and_iec_registry(isolated_operational_db: Path) -> None:
    conn = sqlite3.connect(isolated_operational_db)
    try:
        alerts = {r[0] for r in conn.execute("SELECT alert_id FROM alerts")}
        assert {f"ALT-SG3-D{n:04d}" for n in range(1, 97)} <= alerts
        assert "ALT-2026-0412" in alerts and "ALT-2026-0001" in alerts  # showcase + legacy v1 dev stay seeded
        assert not any(a.startswith(("ALT-SG3-H", "ALT-SG3-C")) for a in alerts), "held-out must never be seeded"
        swift = conn.execute(
            "SELECT currency, original_amount, fx_rate_to_inr FROM transactions WHERE channel = 'SWIFT'"
        ).fetchall()
        assert swift and all(cur != "INR" and orig and rate for cur, orig, rate in swift)
        assert conn.execute("SELECT COUNT(*) FROM commercial_registry WHERE entity_type = 'IEC_EXPORTER'").fetchone()[0]
        banks = {r[0] for r in conn.execute("SELECT bank_name FROM banks")}
        assert {"State Bank of India", "HDFC Bank"} <= banks
        countries = {r[0] for r in conn.execute("SELECT DISTINCT country FROM customers")}
        assert "IN" in countries and len(countries) > 1
    finally:
        conn.close()


def test_seeder_refuses_held_out_case(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    from src.db.database import get_db
    from src.db.seeder import upsert_case_into_db

    with get_db() as conn, pytest.raises(PermissionError):
        upsert_case_into_db(conn, v3_cases["held_out"][0])


@pytest.mark.asyncio
async def test_bank_records_and_graph_engine_carry_foreign_legs(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    from src.mcp_servers.client import call_mcp_tool

    case = _foreign_dev_case(v3_cases)
    leg = next(t for t in case["transactions"] if t["currency"] != "INR")
    raw = await call_mcp_tool(
        "bank-records", "get_account_transactions", {"account_id": leg["sender_account"], "days_back": 365}
    )
    rows = {t["tx_id"]: t for t in raw["transactions"]}
    got = rows[leg["tx_id"]]
    assert got["currency"] == leg["currency"] and got["amount_inr"] == leg["amount_inr"]
    assert Decimal(got["original_amount"]) == Decimal(leg["original_amount"])
    assert Decimal(got["fx_rate_to_inr"]) == Decimal(leg["fx_rate_to_inr"])

    flows = await call_mcp_tool(
        "graph-engine",
        "find_candidate_fund_flows",
        {"root_account": case["root_account"], "transactions": case["transactions"]},
    )
    assert flows.get("status") == "ok", flows
    bad = await call_mcp_tool(
        "graph-engine",
        "find_candidate_fund_flows",
        {"root_account": case["root_account"], "transactions": [{**leg, "currency": "usd"}]},
    )
    assert bad.get("status") == "error", "currency must be an ISO 4217 code"


@pytest.mark.asyncio
async def test_kyc_profile_reports_overseas_country_from_db(v3_cases: dict[str, list[dict[str, Any]]]) -> None:
    from src.mcp_servers.client import call_mcp_tool

    acc, kyc = next(
        (a, k) for c in v3_cases["dev"] for a, k in c["kyc_profiles"].items() if k["country"] != "IN"
    )
    out = await call_mcp_tool("bank-records", "get_kyc_profile", {"account_id": acc})
    assert out["country"] == kyc["country"] and out["bank_name"] == kyc["bank_name"]


def test_v4_database_migrates_to_v5_keeping_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "v4.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE alerts (alert_id TEXT PRIMARY KEY);"
        "CREATE TABLE transactions (txn_id TEXT PRIMARY KEY, from_account_id TEXT, to_account_id TEXT,"
        " amount_inr TEXT NOT NULL, txn_timestamp TEXT NOT NULL,"
        " channel TEXT CHECK (channel IN ('IMPS', 'NEFT', 'RTGS', 'UPI')), memo_text TEXT);"
        "CREATE TABLE commercial_registry (registry_id TEXT PRIMARY KEY, customer_id TEXT,"
        " entity_type TEXT CHECK (entity_type IN ('MARKETPLACE', 'EMPLOYER', 'NGO_80G', 'CHIT_FUND', 'MERCHANT')),"
        " registration_number TEXT UNIQUE NOT NULL, status TEXT, registered_since TEXT NOT NULL);"
        "INSERT INTO transactions VALUES ('T1', NULL, NULL, '10.00', '2026-01-01T00:00:00Z', 'NEFT', 'm');"
        "INSERT INTO commercial_registry VALUES ('R1', NULL, 'MERCHANT', 'N1', 'ACTIVE', '2020-04-01');"
        "PRAGMA user_version = 4;"
    )
    conn.close()
    monkeypatch.setenv("SQLITE_DB_PATH", str(db))
    from src.db import database

    database.reset_db_init()
    database.init_db(force=True)
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == database.SCHEMA_VERSION == 5
        assert conn.execute("SELECT txn_id, currency, channel FROM transactions").fetchall() == [("T1", "INR", "NEFT")]
        assert conn.execute("SELECT registry_id FROM commercial_registry").fetchall() == [("R1",)]
        conn.execute(
            "INSERT INTO transactions (txn_id, amount_inr, txn_timestamp, channel, currency, original_amount, "
            "fx_rate_to_inr) VALUES ('T2', '880.00', '2026-01-02T00:00:00Z', 'SWIFT', 'USD', '10.00', '88')"
        )
        conn.execute(
            "INSERT INTO commercial_registry VALUES ('R2', NULL, 'IEC_EXPORTER', 'N2', 'ACTIVE', '2015-04-01')"
        )
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        assert {"idx_txn_from", "idx_txn_to"} <= names
    finally:
        conn.close()


def test_pii_masking_leaves_large_inr_amounts_intact() -> None:
    from src.guardrails.guardrails import mask_pii

    for text in ('{"declared_annual_income_inr": "1800000088.00"}', "INR 7500000000.00", "INR 123456789012.00"):
        assert mask_pii(text) == (text, [])
    assert mask_pii("acct 123456789012 now")[1] == ["aadhaar"]
    assert mask_pii("call 9876543210")[1] == ["phone"]
    assert mask_pii("a/c 1234567890123")[1] == ["account_number"]


# --------------------------------------------------------------------------- eval routing


def test_default_splits_are_v3_and_v2_stays_reachable() -> None:
    for name in ("dev", "held_out", "challenge"):
        assert SPLIT_DIRS[name] == SPLIT_DIRS[f"v3_{name}"] == (V3_DIRS[name],)
        assert SPLIT_DIRS[f"v2_{name}"] == (Path(f"{'data' if name == 'dev' else 'eval'}/golden_v2/{name}"),)
    assert len(load_cases("held_out")) == 192 and len(load_cases("v2_held_out")) == 120
    assert CHALLENGE_SLICE_FOR["held_out"] == "challenge" and CHALLENGE_SLICE_FOR["v2_held_out"] == "v2_challenge"
    assert DEV_SPLIT_FOR.get("held_out", "dev") == "dev" and DEV_SPLIT_FOR["fresh_holdout"] == "v2_dev"
    assert all(not any(p.parts[:2] == ("eval", "golden_v3_sg") for p in dirs) for dirs in [SPLIT_DIRS["all_labeled"]])


# --------------------------------------------------------------------------- importer reproducibility


WORKBOOKS = (
    Path("data/AuditGuard_golden_v3_SG_Master_Handover.xlsx"),
    Path("data/AuditGuard_golden_v3_SG_Fraudulent_vs_Legitimate.xlsx"),
)


@pytest.mark.skipif(
    not all(p.exists() for p in WORKBOOKS), reason="handover workbooks are gitignored (they hold held-out labels)"
)
def test_reimport_from_workbooks_is_byte_identical(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("openpyxl")
    from data.generator_v3 import import_xlsx

    out_dirs = {split: tmp_path / split for split in V3_DIRS}
    monkeypatch.setattr(import_xlsx, "SPLIT_DIRS", out_dirs)
    monkeypatch.setattr(import_xlsx, "SUMMARY_PATH", tmp_path / "summary.json")
    summary = import_xlsx.import_workbooks(*WORKBOOKS)
    assert summary["counts"] == {"dev": 96, "held_out": 192, "challenge": 32, "total": 320}
    assert summary["labeled_workbook_cross_check"] == {"labeled_cases": 240, "labeled_transactions": 5670}
    for split, repo_dir in V3_DIRS.items():
        repo = {p.name: p.read_bytes() for p in repo_dir.glob("*.json")}
        fresh = {p.name: p.read_bytes() for p in out_dirs[split].glob("*.json")}
        assert repo == fresh, f"{repo_dir} differs from a fresh import"
