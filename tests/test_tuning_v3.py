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


@pytest.mark.asyncio
async def test_db_registry_answers_name_their_account() -> None:
    from src.mcp_servers.client import call_mcp_tool

    case = json.loads((DEV / "CASE-SG3-0018.json").read_text(encoding="utf-8"))  # seeded dev case (DB path)
    root = case["root_account"]
    hit = await call_mcp_tool("bank-records", "check_commercial_registry",
                              {"entity_name": case["kyc_profiles"][root]["entity_name"], "account_id": root})
    miss = await call_mcp_tool("bank-records", "check_commercial_registry",
                               {"entity_name": "Nobody Traders", "account_id": "ACC-NOPE-1"})
    assert hit["is_registered"] is True and hit["account_id"] == root and hit["registered_since"]
    assert miss["registry_status"] == "NOT_FOUND" and miss["account_id"] == "ACC-NOPE-1"


def test_c2_reporter_gets_versioned_rules_and_corroboration_facts() -> None:
    from src.agent.prompts import render_c2_reporter_instruction
    from src.core.corroboration import corroboration_facts

    text = render_c2_reporter_instruction()
    assert text.startswith("[PROMPT_VERSION=1.1.0 | AGENT=c2_reporter_critic]")
    assert "corroboration.pending_documents" in text and "corroborated_benign" in text
    profile = {**_root(), "kyc_notes": "Declared business activity; KYC refresh pending."}
    facts = corroboration_facts(ROOT, [profile], [PATH], SCATTER_GATHER, {})
    assert facts["pending_documents"] and facts["root_turnover_cover_ratio"] == "10.00"
    assert facts["corroborated_benign"] is True


# --------------------------------------------------------------------------- pending-evidence disposition guard


def _guard(disposition: str, *profiles: dict[str, Any], root: str = ROOT, **kwargs: Any) -> Any:
    from src.agent.disposition_guard import apply_pending_evidence_guard
    from src.models import DispositionDecision

    registry = {f"KYC-{p['account_id']}": p for p in profiles}
    return apply_pending_evidence_guard(
        DispositionDecision(disposition),
        "Model rationale.",
        ["Invoices"],
        list(profiles),
        registry,
        root_account=root,
        **kwargs,
    )


def test_guard_defers_escalation_and_closure_while_evidence_is_pending() -> None:
    pending = {"account_id": ROOT, "kyc_notes": "Registry lookup NOT_FOUND; KYC refresh pending."}
    for disposition in ("escalate_str", "close_benign"):
        res = _guard(disposition, pending)
        assert res.applied and res.disposition.value == "request_info"
        assert f"The model recommended {disposition}" in res.rationale
        assert f"KYC refresh pending (KYC-{ROOT})" in res.rationale
        assert res.missing_evidence[0] == "Invoices" and len(res.missing_evidence) == 2


def test_guard_forces_escalate_on_sanctions_close() -> None:
    hit = {"account_id": ROOT, "sanctions_flag": True, "kyc_notes": "Watchlist match."}
    res = _guard("close_benign", hit)
    assert res.applied and res.disposition.value == "escalate_str"
    assert "sanctions watchlist" in res.rationale


def test_guard_defers_pep_without_multihop() -> None:
    pep = {"account_id": ROOT, "pep_flag": True, "kyc_notes": "Politically exposed person."}
    res = _guard("close_benign", pep)
    assert res.applied and res.disposition.value == "request_info"
    assert "PEP" in res.rationale


def test_guard_defers_when_root_kyc_never_fetched() -> None:
    res = _guard("close_benign")
    assert res.applied and res.disposition.value == "request_info"
    assert any("Missing KYC profile" in e for e in res.missing_evidence)


def test_guard_leaves_other_cases_alone() -> None:
    pending = {"account_id": ROOT, "kyc_notes": "Downstream correspondent bank statement pending"}
    assert not _guard("request_info", pending).applied
    assert not _guard("escalate_str", {**pending, "sanctions_flag": True}).applied, "sanctions stay decisive"
    assert not _guard("escalate_str", {"account_id": ROOT, "kyc_notes": "Periodic KYC refresh logged."}).applied


@pytest.mark.asyncio
async def test_c1_finish_escalating_a_pending_evidence_case_is_deferred_and_verified(tmp_path: Path) -> None:
    from eval.run_eval import run_case
    from src.guardrails.hooks import decode_llm_tool_content
    from tests.fakes import FakeLLM, make_tool_turn

    case = json.loads((DEV / "CASE-SG3-0022.json").read_text(encoding="utf-8"))  # KYC refresh pending
    root = case["root_account"]

    def outputs(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        by_name: dict[str, list[dict[str, Any]]] = {}
        for m in messages:
            if m.get("role") == "tool" and m.get("name"):
                by_name.setdefault(str(m["name"]), []).append(decode_llm_tool_content(str(m["content"])))
        return by_name

    def finish_turn(messages: list[dict[str, Any]], _: Any) -> Any:
        out = outputs(messages)
        clause = out["search_regulations"][-1]["clauses"][0]["clause_id"]
        kyc_id = out["get_kyc_profile"][0]["evidence_id"]
        hyp = {"explanation": f"Root {kyc_id} is unregistered.", "confidence": "0.80", "supporting_evidence": [kyc_id],
               "evidence_ids": [kyc_id], "regulatory_citations": [clause]}
        return make_tool_turn(("finish", {
            "recommended_disposition": "escalate_str", "confidence_score": "0.80",
            "recommendation_rationale": f"Unregistered root {kyc_id} under {clause}.",
            "suspicious_hypothesis": hyp, "benign_hypothesis": {**hyp, "confidence": "0.20"},
            "missing_evidence": ["GST registration"], "regulatory_citations": [clause]}))

    fake = FakeLLM([
        make_tool_turn(("get_alert_context", {"alert_id": case["alert_id"]})),
        make_tool_turn(("get_kyc_profile", {"account_id": root}),
                       ("search_regulations", {"query": "scatter gather layering red flags", "top_k": 3})),
        finish_turn,
    ], runs_dir=tmp_path / "runs", run_id="guard_e2e")
    result = await run_case(case, "c1_single", llm_client=fake, llm_mode="live", seed=42)
    assert result["disposition"] == "request_info" and result["disposition_guard_applied"] is True
    assert result.get("error") in (None, ""), result.get("error")


# --------------------------------------------------------------------------- repair finish merges the previous attempt


def test_repair_finish_keeps_fields_the_model_did_not_resend() -> None:
    from src.agent.finish_repair import merge_finish_attempts

    first = {**_BASE, "suspicious_hypothesis": _HYP, "benign_hypothesis": {**_HYP, "confidence": "0.20"},
             "missing_evidence": ["x"]}
    repair = {"recommendation_rationale": "Corrected rationale citing PATH-T9.", "recommended_disposition": None,
              "suspicious_hypothesis": {"explanation": "Corrected explanation via PATH-T9."}}
    merged = merge_finish_attempts(first, repair)
    sub = _finish(merged)
    assert sub.recommended_disposition == "escalate_str"  # kept from the first attempt
    assert sub.recommendation_rationale.startswith("Corrected")
    assert sub.suspicious_hypothesis.explanation.startswith("Corrected")
    assert sub.suspicious_hypothesis.confidence == Decimal("0.70")  # kept per field
    assert sub.benign_hypothesis.confidence == Decimal("0.20")


@pytest.mark.asyncio
async def test_c1_partial_repair_finish_is_merged_and_verified(tmp_path: Path) -> None:
    from eval.run_eval import run_case
    from src.guardrails.hooks import decode_llm_tool_content
    from tests.fakes import FakeLLM, make_tool_turn

    case = json.loads((DEV / "CASE-SG3-0015.json").read_text(encoding="utf-8"))  # decoy-memo layering, no pending docs
    root = case["root_account"]

    def outputs(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        by_name: dict[str, list[dict[str, Any]]] = {}
        for m in messages:
            if m.get("role") == "tool" and m.get("name"):
                by_name.setdefault(str(m["name"]), []).append(decode_llm_tool_content(str(m["content"])))
        return by_name

    def first_finish(messages: list[dict[str, Any]], _: Any) -> Any:
        out = outputs(messages)
        clause = out["search_regulations"][-1]["clauses"][0]["clause_id"]
        kyc_id = out["get_kyc_profile"][0]["evidence_id"]
        hyp = {"explanation": f"Root {kyc_id} is unregistered.", "confidence": "0.80", "supporting_evidence": [kyc_id],
               "evidence_ids": [kyc_id], "regulatory_citations": [clause]}
        return make_tool_turn(("finish", {  # no confidence_score: rejected by schema validation
            "recommended_disposition": "escalate_str",
            "recommendation_rationale": f"Unregistered root {kyc_id} under {clause}.",
            "suspicious_hypothesis": hyp, "benign_hypothesis": {**hyp, "confidence": "0.20"},
            "missing_evidence": ["GST registration"], "regulatory_citations": [clause]}))

    fake = FakeLLM([
        make_tool_turn(("get_alert_context", {"alert_id": case["alert_id"]})),
        make_tool_turn(("get_kyc_profile", {"account_id": root}),
                       ("search_regulations", {"query": "scatter gather layering red flags", "top_k": 3})),
        first_finish,
        make_tool_turn(("finish", {"confidence_score": "0.80"})),  # the repair resends only the missing field
    ], runs_dir=tmp_path / "runs", run_id="merge_e2e")
    result = await run_case(case, "c1_single", llm_client=fake, llm_mode="live", seed=42)
    assert result["disposition"] == "escalate_str"
    assert result.get("error") in (None, ""), result.get("error")


# --------------------------------------------------------------------------- C1 gets two finish repairs


def test_c1_finish_window_reserves_two_repair_turns() -> None:
    from src.agent.loop import _select_turn_tools
    from src.config import get_policy

    assert get_policy().agent_limits.c1_finish_repairs == 2 and get_policy().agent_limits.c2_finish_repairs == 1
    tools = [{"function": {"name": "get_kyc_profile"}}, {"function": {"name": "finish"}}]
    msgs: list[dict[str, Any]] = []
    assert _select_turn_tools(8, 12, tools, msgs, repairs=2) == tools and msgs == []
    assert [t["function"]["name"] for t in _select_turn_tools(9, 12, tools, msgs, repairs=2)] == ["finish"]
    assert len(msgs) == 1 and "last 2 turns are kept for repairing" in msgs[0]["content"]


@pytest.mark.asyncio
async def test_c1_second_repair_rescues_a_finish_rejected_twice(tmp_path: Path) -> None:
    from eval.run_eval import run_case
    from src.guardrails.hooks import decode_llm_tool_content
    from tests.fakes import FakeLLM, make_tool_turn

    case = json.loads((DEV / "CASE-SG3-0015.json").read_text(encoding="utf-8"))
    root = case["root_account"]

    def outputs(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        by_name: dict[str, list[dict[str, Any]]] = {}
        for m in messages:
            if m.get("role") == "tool" and m.get("name"):
                by_name.setdefault(str(m["name"]), []).append(decode_llm_tool_content(str(m["content"])))
        return by_name

    def finish(rationale_extra: str, *, with_confidence: bool) -> Any:
        def turn(messages: list[dict[str, Any]], _: Any) -> Any:
            out = outputs(messages)
            clause = out["search_regulations"][-1]["clauses"][0]["clause_id"]
            kyc_id = out["get_kyc_profile"][0]["evidence_id"]
            hyp = {"explanation": f"Root {kyc_id} is unregistered.", "confidence": "0.80",
                   "supporting_evidence": [kyc_id], "evidence_ids": [kyc_id], "regulatory_citations": [clause]}
            args: dict[str, Any] = {
                "recommended_disposition": "escalate_str",
                "recommendation_rationale": f"Unregistered root {kyc_id} under {clause}.{rationale_extra}",
                "suspicious_hypothesis": hyp, "benign_hypothesis": {**hyp, "confidence": "0.20"},
                "missing_evidence": ["GST registration"], "regulatory_citations": [clause]}
            if with_confidence:
                args["confidence_score"] = "0.80"
            return make_tool_turn(("finish", args))
        return turn

    fake = FakeLLM([
        make_tool_turn(("get_alert_context", {"alert_id": case["alert_id"]})),
        make_tool_turn(("get_kyc_profile", {"account_id": root}),
                       ("search_regulations", {"query": "scatter gather layering red flags", "top_k": 3})),
        finish("", with_confidence=False),  # 1st: schema error (no confidence_score)
        finish(" Funds retained 37.5% at intermediaries.", with_confidence=True),  # 2nd: ungrounded percentage
        finish("", with_confidence=True),  # 3rd: clean
    ], runs_dir=tmp_path / "runs", run_id="two_repairs")
    result = await run_case(case, "c1_single", llm_client=fake, llm_mode="live", seed=42)
    assert result["disposition"] == "escalate_str"
    assert result.get("error") in (None, ""), result.get("error")
    assert len(fake.calls) == 5, "all three finish attempts were needed (schema error, verifier error, clean)"
