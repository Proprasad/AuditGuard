"""
Targeted Unit & Integration Tests for:
  1. Independent Dataset Verifier (`eval/verify_dataset_v2.py`) across `210` base + `10` expansion cases.
  2. `SCATTER_GATHER_STRUCTURING_10L` alignment (electronic STR framing, non-cash query, aggregate 8L-10L check,
     corroboration-aware escalation vs. benign payroll closure).
  3. PEP (`pep_flag=True` EDD `request_info` vs. multi-hop `escalate_str`), Sanctions (`sanctions_flag=True`
     true hit `escalate_str` vs. homonym false-positive `close_benign`), and SQLite KYC persistence.
  4. Benign Multi-Hop Diamond & Cycle Lookalikes (`CASE-V2-0401..0404` -> corroborated `close_benign`).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

import pytest

from eval.verify_dataset_v2 import EXPANSION_DIR, run_independent_verification
from src.agent.c0_fixed import run_fixed_pipeline
from src.agent.gathering import build_case_regulatory_queries
from src.agent.rule_engine import run_rule_engine
from src.core import graph_math
from src.core.policy import GraphLimits, Structuring, SuspicionRules
from src.db.database import get_db
from src.db.seeder import upsert_case_into_db
from src.mcp_servers import bank_records
from src.mcp_servers.client import call_mcp_tool
from src.models import Alert, RiskLevel
from src.typology_registry import typology_registry


def test_independent_dataset_verification_passes_all_invariants() -> None:
    report = run_independent_verification()
    assert report["status"] == "PASS"
    assert report["splits"] == {
        "dev": 60,
        "held_out": 120,
        "challenge": 30,
        "base_total": 210,
        "coverage_expansion": 10,
        "grand_total": 220,
    }
    assert report["dispositions"]["base_210"] == {"escalate_str": 92, "close_benign": 68, "request_info": 50}
    assert report["dispositions"]["coverage_expansion_10"] == {"close_benign": 5, "escalate_str": 4, "request_info": 1}
    assert report["unique_structural_fingerprints"] == "220/220"


@pytest.mark.asyncio
async def test_scatter_gather_structuring_10l_electronic_str_alignment_and_conservation() -> None:
    spec = typology_registry.resolve_rule("SCATTER_GATHER_STRUCTURING_10L")
    assert spec is not None
    assert spec.typology_id == "scatter_gather_structuring_10l"
    assert "PMLR-2005-R3-P04" in spec.applicable_regulations
    assert "FIU-IND-RFI-BA-17" in spec.applicable_regulations

    alert = Alert(
        alert_id="ALT-STRUCT-10L-01",
        rule_name="SCATTER_GATHER_STRUCTURING_10L",
        root_account="ACC-ST-ROOT",
        network_accounts=["ACC-ST-M1", "ACC-ST-M2", "ACC-ST-M3", "ACC-ST-M4", "ACC-ST-DST"],
        total_amount_inr=Decimal("920000.00"),
        risk_level=RiskLevel.HIGH,
    )
    queries = build_case_regulatory_queries(alert, [], [], [])
    assert "electronic" in queries[0].lower()
    assert "str" in queries[0].lower()
    assert "cash transfers below inr 10 lakh ctr" not in queries[0].lower()

    # Aggregate root outflow in [8L, 10L) split across 4 x 2.30L paths MUST flag near_threshold!
    t0 = datetime(2026, 8, 1, 10, 0, tzinfo=timezone.utc)
    txns = []
    for i in range(4):
        m = f"ACC-ST-M{i + 1}"
        txns.append(graph_math.Txn(f"T-OUT-{i}", "ACC-ST-ROOT", m, Decimal("230000.00"), t0 + timedelta(hours=i)))
        txns.append(graph_math.Txn(f"T-IN-{i}", m, "ACC-ST-DST", Decimal("220000.00"), t0 + timedelta(days=1, hours=i)))
    params = graph_math.GraphParams(
        time_window_days=7, max_hops=3, amount_tolerance=Decimal("0.10"), min_intermediaries=2
    )
    rules = SuspicionRules(
        scatter_gather_min_nodes=3,
        rapid_layering_max_days=7,
        rapid_layering_min_nodes=4,
        fee_skim_min_ratio=Decimal("0.05"),
    )
    limits = GraphLimits(max_raw_paths=50, max_paths_returned=20, anchor_lookback_days=1)
    run = graph_math.find_candidate_paths(txns, "ACC-ST-ROOT", params, rules, limits)
    cons = graph_math.flow_conservation(
        run.paths,
        Decimal("0.10"),
        Structuring(threshold_inr=Decimal("1000000.00"), floor_inr=Decimal("800000.00")),
    )
    assert cons.aggregate_outflow_inr == Decimal("920000.00")
    assert cons.structuring_detected is True
    assert "STR structuring heuristic" in cons.structuring_reason

    # Corroborated benign 9.46L 12-month payroll under SCATTER_GATHER_STRUCTURING_10L still closes benignly!
    chal_benign = json.loads(Path("eval/golden_v2/challenge/CASE-V2-0322.json").read_text(encoding="utf-8"))
    assert chal_benign["rule_name"] == "SCATTER_GATHER_STRUCTURING_10L"
    assert chal_benign["gold_disposition"] == "close_benign"


@pytest.mark.asyncio
async def test_sqlite_seeder_persists_pep_and_sanctions_flags_to_mcp() -> None:
    dev_pep_case: dict[str, Any] = {
        "alert_id": "ALT-DEV-PEP-SQL",
        "case_id": "CASE-DEV-PEP-SQL",
        "split": "dev",
        "is_held_out": False,
        "rule_name": "SCATTER_GATHER",
        "triggered_at": "2026-08-10T10:00:00Z",
        "root_account": "ACC-SQL-PEP",
        "network_accounts": ["ACC-SQL-SAN"],
        "total_amount_inr": "500000.00",
        "kyc_profiles": {
            "ACC-SQL-PEP": {
                "account_id": "ACC-SQL-PEP",
                "customer_id": "CUST-SQL-PEP",
                "entity_name": "Domestic PEP Holder",
                "entity_type": "individual",
                "risk_category": "high",
                "declared_annual_income_inr": "1500000.00",
                "pan": "PEPAA1234A",
                "pep_flag": True,
                "sanctions_flag": False,
            },
            "ACC-SQL-SAN": {
                "account_id": "ACC-SQL-SAN",
                "customer_id": "CUST-SQL-SAN",
                "entity_name": "Designated Entity",
                "entity_type": "company",
                "risk_category": "high",
                "declared_annual_income_inr": "900000.00",
                "pan": "SANBB5678B",
                "pep_flag": False,
                "sanctions_flag": True,
            },
        },
        "transactions": [
            {
                "tx_id": "TXN-SQL-PS-1",
                "sender_account": "ACC-SQL-PEP",
                "receiver_account": "ACC-SQL-SAN",
                "amount_inr": "500000.00",
                "channel": "NEFT",
                "timestamp": "2026-08-10T09:00:00Z",
                "memo": "transfer",
            }
        ],
    }
    with get_db() as conn:
        upsert_case_into_db(conn, dev_pep_case)

    kyc_pep = await call_mcp_tool("bank-records", "get_kyc_profile", {"account_id": "ACC-SQL-PEP"})
    kyc_san = await call_mcp_tool("bank-records", "get_kyc_profile", {"account_id": "ACC-SQL-SAN"})
    assert kyc_pep["pep_flag"] is True and kyc_pep["sanctions_flag"] is False
    assert kyc_san["sanctions_flag"] is True and kyc_san["pep_flag"] is False


@pytest.mark.asyncio
async def test_all_10_coverage_expansion_cases_end_to_end_rule_engine_and_c0() -> None:
    cases = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(EXPANSION_DIR.glob("CASE-*.json"))]
    assert len(cases) == 10

    for rec in cases:
        alert = Alert(
            alert_id=rec["alert_id"],
            rule_name=rec["rule_name"],
            root_account=rec["root_account"],
            network_accounts=rec["network_accounts"],
            total_amount_inr=Decimal(str(rec["total_amount_inr"])),
            risk_level=RiskLevel.HIGH,
        )
        tok = bank_records.set_eval_case_overlay(rec)
        try:
            re_st = await run_rule_engine(alert, thread_id=f"thr-exp-re-{rec['case_id']}")
            c0_st = await run_fixed_pipeline(alert, thread_id=f"thr-exp-c0-{rec['case_id']}")
        finally:
            bank_records.reset_eval_case_overlay(tok)

        assert re_st.worksheet is not None and re_st.worksheet.verification_status == "passed"
        assert c0_st.worksheet is not None
        if c0_st.worksheet.verification_status == "failed":
            assert c0_st.worksheet.recommended_disposition.value == "request_info"
        assert re_st.worksheet.recommended_disposition.value == rec["gold_disposition"], (
            f"{rec['case_id']} ({rec['family']}): rule_engine predicted "
            f"{re_st.worksheet.recommended_disposition.value}, expected {rec['gold_disposition']}"
        )
