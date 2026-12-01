"""
Regressions for the 2026-12-01 tuning of C0, the rule engine and C2's deterministic specialists on golden_v3_sg dev
(docs/preregistration.md, amendment 2026-12-01b). Tuned on dev only; held-out was scored after freezing.

1. Turnover corroboration: an established, active registration of a business entity whose declared turnover is at
   least 5x the root's outflow explains a scatter-gather (no 12-month cadence needed). Individuals, younger
   registrations, lower cover, high-risk parties and screening hits are not corroborated this way.
2. Unexplained leg: the root's largest payment to an account with no other activity, while other recipients forward
   funds, blocks auto-close. A plain fan-out (payroll) singles nothing out.
3. Pending evidence: a KYC note recording an outstanding correspondent statement or KYC refresh is explicit missing
   data (request_info); a PEP's pending source-of-wealth declaration is not (handled by PEP EDD).
"""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from typing import Any

import pytest

from src.core.corroboration import (
    TURNOVER_COVER_RATIO,
    CorroborationAssessment,
    assess_registration_corroboration,
    detect_missing_data,
    find_unexplained_root_legs,
    root_turnover_cover_ratio,
)
from src.models import FundFlowPath

ROOT = "ACC-T9-RT00"


def _tx(tx_id: str, sender: str, receiver: str, amount: str, day: int) -> dict[str, Any]:
    return {
        "tx_id": tx_id,
        "sender_account": sender,
        "receiver_account": receiver,
        "amount_inr": amount,
        "timestamp": f"2026-03-{day:02d}T10:00:00Z",
    }


SCATTER_GATHER = [
    _tx("T1", ROOT, "IN01", "400000.00", 1),
    _tx("T2", ROOT, "IN02", "400000.00", 2),
    _tx("T3", "IN01", "DS01", "390000.00", 9),
    _tx("T4", "IN02", "DS01", "395000.00", 10),
]
PATH = FundFlowPath(
    path_id="PATH-T9",
    nodes=[ROOT, "IN01", "DS01"],
    edge_tx_ids=["T1", "T3"],
    total_outflow_inr=Decimal("800000.00"),
    total_consolidated_inr=Decimal("785000.00"),
    net_difference_inr=Decimal("15000.00"),
    retention_pct=Decimal("1.88"),
    hop_count=2,
    time_span_days=Decimal("9"),
    amount_leaked_ratio=Decimal("0.0188"),
)


def _root(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "account_id": ROOT,
        "entity_type": "company",
        "risk_category": "low",
        "is_commercially_registered": True,
        "declared_annual_income_inr": "8000000.00",  # 10x the 800000.00 outflow
        "registry_check": {"is_registered": True, "registry_status": "ACTIVE", "registered_since": "2015-04-01"},
    }
    return {**base, **over}


def _assess(root_kyc: dict[str, Any], recipients: list[dict[str, Any]] | None = None,
            txs: list[dict[str, Any]] | None = None) -> CorroborationAssessment:
    return assess_registration_corroboration(ROOT, root_kyc, recipients or [], [PATH], txs or SCATTER_GATHER, {})


def test_turnover_corroborates_an_established_business_scatter_gather() -> None:
    corr = _assess(_root())
    assert corr.turnover_cover_ratio == Decimal("10.00")
    assert corr.corroborated_benign and not corr.has_unexplained_multihop
    assert any(r.startswith("declared_turnover_covers_flows") for r in corr.reasons)


@pytest.mark.parametrize(
    ("override", "recipients"),
    [
        ({"entity_type": "individual"}, None),
        ({"declared_annual_income_inr": "3200000.00"}, None),  # 4x: below the 5x cover
        ({"registry_check": {"is_registered": True, "registry_status": "ACTIVE", "registered_since": "2026-01-01"}},
         None),
        ({"risk_category": "high"}, None),
        ({"pep_flag": True}, None),
        ({}, [{"account_id": "IN01", "risk_category": "high"}]),
    ],
)
def test_turnover_does_not_corroborate_weaker_evidence(override: dict[str, Any], recipients: Any) -> None:
    corr = _assess(_root(**override), recipients)
    assert not corr.corroborated_benign and corr.has_unexplained_multihop


def test_cover_ratio_is_five_times_outflow() -> None:
    assert TURNOVER_COVER_RATIO == Decimal("5")
    assert root_turnover_cover_ratio(ROOT, _root(), SCATTER_GATHER) == Decimal("10.00")
    assert root_turnover_cover_ratio(ROOT, _root(declared_annual_income_inr=None), SCATTER_GATHER) is None


def test_terminal_largest_root_leg_beside_forwarding_scatter_blocks_close() -> None:
    txs = [*SCATTER_GATHER, _tx("T5", ROOT, "DS99", "700000.00", 12)]
    assert find_unexplained_root_legs(ROOT, txs) == ["T5"]
    corr = _assess(_root(declared_annual_income_inr="80000000.00"), txs=txs)
    assert corr.unexplained_root_legs == ("T5",) and not corr.corroborated_benign


def test_plain_fan_out_singles_nothing_out() -> None:
    payroll = [_tx(f"P{i}", ROOT, f"EMP{i}", f"{50000 + i * 1000}.00", 1) for i in range(6)]
    assert find_unexplained_root_legs(ROOT, payroll) == []


def _missing_for(notes: str) -> Any:
    corr = _assess(_root())
    profile = {**_root(), "kyc_notes": notes}
    return detect_missing_data(ROOT, [], SCATTER_GATHER, [PATH], [profile], [], corr)


def test_pending_statement_or_kyc_refresh_is_explicit_missing_data() -> None:
    for note in ("Downstream correspondent bank statement pending",
                 "Declared business activity; registry lookup NOT_FOUND; KYC refresh pending."):
        missing = _missing_for(note)
        assert missing.pending_documents and missing.has_explicit_missing_data
    assert not _missing_for("Domestic PEP; updated Source-of-Wealth declaration pending.").pending_documents
    assert not _missing_for("Periodic KYC refresh logged at home branch.").pending_documents


DEV = Path("data/golden_v3_sg/dev")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "expected"),
    [
        ("CASE-SG3-0021", "close_benign"),  # IEC forex trade settlement
        ("CASE-SG3-0020", "close_benign"),  # registered high-velocity look-alike
        ("CASE-SG3-0015", "escalate_str"),  # decoy memos
        ("CASE-SG3-0017", "escalate_str"),  # cross-border FX hops
        ("CASE-SG3-0022", "request_info"),  # registry not found, KYC refresh pending
        ("CASE-SG3-0023", "request_info"),  # withheld hop, correspondent statement pending
        ("CASE-SG3-0024", "escalate_str"),  # unexplained leg (escalate or request_info acceptable)
    ],
)
async def test_rule_engine_on_dev_families(case_id: str, expected: str) -> None:
    from eval.run_eval import run_case

    case = json.loads((DEV / f"{case_id}.json").read_text(encoding="utf-8"))
    result = await run_case(case, "rule_engine", seed=42)
    assert result["disposition"] == expected


# --------------------------------------------------------------------------- C1 finish repair (Qwen garbling)

_HYP = {"explanation": "Root ACC-T9-RT00 consolidates via PATH-T9.", "confidence": "0.70",
        "supporting_evidence": ["PATH-T9"], "contradicting_evidence": [], "evidence_ids": ["PATH-T9"],
        "regulatory_citations": []}
_BASE = {"recommended_disposition": "escalate_str", "confidence_score": "0.70",
         "recommendation_rationale": "Scatter-gather via PATH-T9 consolidates funds.", "regulatory_citations": []}


def _finish(args: dict[str, Any]) -> Any:
    from src.agent.tool_schemas import FinishInvestigationInput

    return FinishInvestigationInput.model_validate(args)


def test_finish_repairs_hypothesis_string_that_swallowed_later_fields() -> None:
    swallowed = (json.dumps(_HYP) + ', "benign_hypothesis": ' + json.dumps({**_HYP, "confidence": "0.30"}) + "}\n"
                 '<parameter=missing_evidence>\n["Beneficiary bank statement"]')
    sub = _finish({**_BASE, "suspicious_hypothesis": swallowed})
    assert sub.suspicious_hypothesis.confidence == Decimal("0.70")
    assert sub.benign_hypothesis.confidence == Decimal("0.30")
    assert sub.missing_evidence == ["Beneficiary bank statement"]


def test_finish_repairs_parameter_tag_hypothesis_with_hoisted_fields_and_list_literals() -> None:
    args = {**_BASE, "suspicious_hypothesis": "<parameter=explanation>\nRoot consolidates via PATH-T9.",
            "confidence": "0.80", "supporting_evidence": "['PATH-T9']", "contradicting_evidence": "[]",
            "evidence_ids": "['PATH-T9']", "benign_hypothesis": _HYP, "missing_evidence": ["Invoices"]}
    sub = _finish(args)
    assert sub.suspicious_hypothesis.explanation.startswith("Root consolidates")
    assert sub.suspicious_hypothesis.confidence == Decimal("0.80")
    assert sub.suspicious_hypothesis.evidence_ids == ["PATH-T9"]


def test_finish_repair_never_invents_missing_fields() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="benign_hypothesis"):
        _finish({**_BASE, "suspicious_hypothesis": json.dumps(_HYP), "missing_evidence": ["x"]})
    with pytest.raises(ValidationError, match="recommended_disposition"):
        _finish({k: v for k, v in {**_BASE, "suspicious_hypothesis": _HYP, "benign_hypothesis": _HYP,
                                   "missing_evidence": ["x"]}.items() if k != "recommended_disposition"})


# --------------------------------------------------------------------------- registry lookup by account ID


@pytest.mark.asyncio
async def test_registry_lookup_resolves_an_account_id_passed_as_entity_name() -> None:
    from src.mcp_servers import bank_records
    from src.mcp_servers.bank_records import CheckCommercialRegistryInput, check_commercial_registry

    case = json.loads((DEV / "CASE-SG3-0018.json").read_text(encoding="utf-8"))
    root = case["root_account"]
    token = bank_records.set_eval_case_overlay(case)
    try:
        by_id_in_name = await check_commercial_registry(CheckCommercialRegistryInput(entity_name=root))
        by_name = await check_commercial_registry(
            CheckCommercialRegistryInput(entity_name=case["kyc_profiles"][root]["entity_name"])
        )
        unknown = await check_commercial_registry(CheckCommercialRegistryInput(entity_name="Nobody Traders"))
    finally:
        bank_records.reset_eval_case_overlay(token)
    assert by_id_in_name["is_registered"] is True and by_id_in_name["evidence_id"] == f"REGISTRY-{root}"
    assert by_name["evidence_id"] == f"REGISTRY-{root}"
    assert unknown["registry_status"] == "NOT_FOUND"


def test_finish_repair_reorders_misplaced_closing_brackets() -> None:
    from src.agent.finish_repair import _balance_brackets

    bad = '{"explanation": "a \\"quoted\\" } word", "evidence_ids": ["PATH-T9"}]'
    assert json.loads(_balance_brackets(bad)) == {"explanation": 'a "quoted" } word', "evidence_ids": ["PATH-T9"]}
    benign = '{"confidence": "0.30", "explanation": "Registered importer.", "supporting_evidence": ["KYC-X"}]'
    sub = _finish({**_BASE, "suspicious_hypothesis": _HYP, "benign_hypothesis": benign, "missing_evidence": ["x"]})
    assert sub.benign_hypothesis.supporting_evidence == ["KYC-X"]
