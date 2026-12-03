"""
Regressions for the 2026-11-30 tuning of C0, the rule engine and C1/C2 on every labeled case (docs/preregistration.md).

1. The verifier reads a percentage's sign: a correct "retention -13.96%" sentence no longer fails, a sign error does.
2. A registry anomaly on a counterparty no longer defers unexplained layering to request_info; one on the root does.
3. C2's regulatory analyst runs concurrently with KYC profiling and no longer reads pending profiles as missing KYC.
4. The C1 tool runtime keeps its last investigative call for the first regulations search, caps per-tool fan-out,
   and registers every path it showed the model.
5. C0 reads its scan from `config/models.yaml`.
6. Tool calls a local model wrote as text (Qwen `<tool_call>` syntax) are recovered.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from src.config import get_policy
from src.core.corroboration import MissingDataReport, registry_gap_is_critical, root_registry_issue
from src.core.scoring import EvidenceFeatures, rubric_scores
from src.core.verifier import verify_worksheet
from src.core.verifier_patterns import extract_prose_percentages

ROOT = "ACC-T001-RT00"


def _negative_retention_ws(sentence: str) -> tuple[dict[str, Any], dict[str, Any]]:
    path = {
        "path_id": "PATH-NEG",
        "nodes": [ROOT, "ACC-T001-IN01", "ACC-T001-NS01"],
        "total_outflow_inr": "100000.00",
        "total_consolidated_inr": "113960.00",
        "net_difference_inr": "-13960.00",
        "retention_pct": "-13.96",
        "hop_count": 2,
        "time_span_days": "3",
        "amount_leaked_ratio": "0.1396",
    }
    registry: dict[str, Any] = {"PATH-NEG": path, "FIU-IND-RFI-BA-01": {"clause_id": "FIU-IND-RFI-BA-01"}}
    ws = {
        "alert_id": "ALT-T001",
        "recommended_disposition": "request_info",
        "recommendation_rationale": sentence,
        "confidence_score": "0.50",
        "candidate_paths": [path],
        "regulatory_citations": ["FIU-IND-RFI-BA-01"],
        "alert_amount_inr": "100000.00",
        "missing_evidence": ["Beneficiary bank statement"],
    }
    return ws, registry


def _pct_codes(sentence: str) -> list[str]:
    ws, registry = _negative_retention_ws(sentence)
    return [d.code for d in verify_worksheet(ws, registry).discrepancies if "PERCENTAGE" in d.code]


def test_negative_retention_quoted_with_its_sign_is_grounded() -> None:
    assert _pct_codes("Path [PATH-NEG] consolidated more than it dispersed (retention -13.96%).") == []


def test_dropping_the_sign_of_a_percentage_is_caught() -> None:
    assert _pct_codes("Path [PATH-NEG] retained 13.96% of the outflow.") == ["UNGROUNDED_PERCENTAGE"]


def test_a_range_is_not_read_as_a_negative_percentage() -> None:
    assert extract_prose_percentages("fees of 10-15% were skimmed") == [("15%", Decimal("15.00"))]


def _missing(*entries: str) -> MissingDataReport:
    return MissingDataReport(has_explicit_missing_data=bool(entries), stale_or_conflicting_registry=tuple(entries))


def test_counterparty_registry_conflict_does_not_defer_unexplained_layering() -> None:
    missing = _missing("ACC-T001-NS04:CONFLICTING_KYC_VS_REGISTRY")
    assert not root_registry_issue(ROOT, missing)
    assert not registry_gap_is_critical(ROOT, missing, unexplained_layering=True)
    assert registry_gap_is_critical(ROOT, missing, unexplained_layering=False), "nothing else suspicious: defer"


@pytest.mark.parametrize("status", ["EXPIRED", "REVOKED", "SUSPENDED", "CONFLICTING_KYC_VS_REGISTRY"])
def test_root_registry_anomaly_always_defers(status: str) -> None:
    missing = _missing(f"{ROOT}:{status}")
    assert root_registry_issue(ROOT, missing)
    assert registry_gap_is_critical(ROOT, missing, unexplained_layering=True)


def test_no_registry_anomaly_is_never_a_registry_gap() -> None:
    assert not registry_gap_is_critical(ROOT, _missing(), unexplained_layering=False)


def test_no_consolidation_at_max_scope_moves_a_registered_low_risk_root_to_closure() -> None:
    cfg = get_policy().scoring
    without = rubric_scores(EvidenceFeatures(low_kyc_risk=True), cfg)
    with_it = rubric_scores(EvidenceFeatures(low_kyc_risk=True, no_consolidation_at_max_scope=True), cfg)
    assert without.benign < cfg.disposition_threshold <= with_it.benign
    assert "no_consolidation_at_max_scope" in cfg.benign_weights


def test_pending_profiles_are_not_read_as_missing_kyc() -> None:
    from src.agent.gathering import _missing_evidence_query

    assert "KYC unavailable" in _missing_evidence_query([], [], [])
    assert "KYC unavailable" not in _missing_evidence_query([], [], [], profiles_pending=True)
    assert "KYC unavailable" in _missing_evidence_query(
        [], [], ["KYC unavailable for ACC-X: TIMEOUT"], profiles_pending=True
    ), "a real KYC error still asks for fresh CDD"


@pytest.mark.asyncio
async def test_last_investigative_call_is_reserved_for_regulations() -> None:
    from src.agent.tooling import GuardedToolbox
    from src.agent.tools import AgentToolRuntime
    from src.api.deps import alert_from_db
    from src.core.policy import BudgetLedger

    ledger = BudgetLedger(get_policy().budgets)
    box = GuardedToolbox("c1_single", ledger, "thr-reserve")
    rt = AgentToolRuntime(role="c1_single", box=box, alert=alert_from_db("ALT-2026-0412"))
    while ledger.calls_used + 2 < ledger.budgets.max_tool_calls:
        assert ledger.try_consume_tool_call().allowed
    res = await rt.execute("get_kyc_profile", {"account_id": "ACC-ROOT-001"})
    assert res["error_code"] == "BUDGET_RESERVED_FOR_REGULATIONS"
    assert rt._refusal("search_regulations") is None and rt._refusal("finish") is None
    rt.regulatory_clauses.append({"clause_id": "FIU-IND-RFI-BA-01"})
    assert rt._refusal("get_kyc_profile") is None, "once a passage is retrieved the slot is free"


def test_c0_scan_comes_from_policy() -> None:
    from src.agent.c0_fixed import _c0_graph_params

    class _Ctx:
        policy = get_policy()

    params = _c0_graph_params(_Ctx())  # type: ignore[arg-type]
    c0 = get_policy().c0_fixed
    assert (params.time_window_days, params.max_hops) == (c0.window_days, c0.max_hops) == (30, 4)


@pytest.mark.asyncio
async def test_kyc_fan_out_is_capped_without_spending_budget() -> None:
    from src.agent.tooling import GuardedToolbox
    from src.agent.tools import AgentToolRuntime
    from src.api.deps import alert_from_db
    from src.core.policy import BudgetLedger

    quota = get_policy().agent_limits.tool_quotas["get_kyc_profile"]
    ledger = BudgetLedger(get_policy().budgets)
    rt = AgentToolRuntime(role="c1_single", box=GuardedToolbox("c1_single", ledger, "thr-quota"),
                          alert=alert_from_db("ALT-2026-0412"))
    for _ in range(quota):
        assert rt._refusal("get_kyc_profile") is None
    used = ledger.calls_used
    res = await rt.execute("get_kyc_profile", {"account_id": "ACC-ROOT-001"})
    assert res["error_code"] == "TOOL_QUOTA_EXCEEDED"
    assert ledger.calls_used == used, "a refused call costs no budget"
    assert rt._refusal("search_regulations") is None


def test_every_path_shown_to_the_model_is_citable() -> None:
    from src.agent.tooling import GuardedToolbox
    from src.agent.tools import _on_flows, AgentToolRuntime
    from src.api.deps import alert_from_db
    from src.core.policy import BudgetLedger

    def _p(i: int) -> dict[str, Any]:
        return {"path_id": f"PATH-{i:012d}", "nodes": [ROOT, f"ACC-T001-IN{i:02d}", "ACC-T001-NS01"],
                "edge_tx_ids": [], "total_outflow_inr": "100.00", "total_consolidated_inr": "90.00",
                "net_difference_inr": "10.00", "retention_pct": "10.00", "amount_leaked_ratio": "0.1000",
                "hop_count": 2, "time_span_days": "1", "is_suspicious": False, "suspicion_reason": "none"}

    rt = AgentToolRuntime(role="c1_single", box=GuardedToolbox("c1_single", BudgetLedger(get_policy().budgets)),
                          alert=alert_from_db("ALT-2026-0412"))
    _on_flows(rt, {"calc_id": "CALC-T", "graph_stats": {}, "paths": [_p(i) for i in range(8)]})
    assert len(rt.fund_flow_paths) == 5
    assert all(f"PATH-{i:012d}" in rt.evidence_registry for i in range(8))


def test_qwen_text_tool_calls_are_recovered_with_exact_numbers() -> None:
    from src.llm.text_tool_calls import extract_text_tool_calls

    text = (
        "Concluding.\n<tool_call>\n<function=finish>\n<parameter=recommended_disposition>\nescalate_str\n"
        "</parameter>\n<parameter=confidence_score>\n0.62\n</parameter>\n<parameter=regulatory_citations>\n"
        '["PMLR-2005-R3-P05"]\n</parameter>\n</function>\n</tool_call>'
    )
    calls, rest = extract_text_tool_calls(text)
    assert rest == "Concluding."
    assert [c["function"]["name"] for c in calls] == ["finish"]
    import json

    args = json.loads(calls[0]["function"]["arguments"])
    assert args == {
        "confidence_score": "0.62",
        "recommended_disposition": "escalate_str",
        "regulatory_citations": ["PMLR-2005-R3-P05"],
    }
    assert extract_text_tool_calls("no calls here") == ([], "no calls here")


def test_refused_calls_do_not_count_as_degraded_evidence() -> None:
    from src.agent.tooling import execution_failures, is_refusal_note

    errors = [
        {"server": "bank-records", "tool": "get_kyc_profile", "error_code": "SPECIALIST_BUDGET_EXCEEDED"},
        {"server": "agent-tools", "tool": "compare_graph_runs", "error_code": "INSUFFICIENT_RUNS"},
        {"server": "agent-tools", "tool": "get_counterparty_history", "error_code": "TOOL_QUOTA_EXCEEDED"},
        {"server": "bank-records", "tool": "get_kyc_profile", "error_code": "TOOL_TIMEOUT"},
    ]
    assert [e["error_code"] for e in execution_failures(errors)] == ["TOOL_TIMEOUT"]
    assert is_refusal_note("Tool error [bank-records.get_kyc_profile]: BUDGET_EXCEEDED")
    assert not is_refusal_note("Tool error [bank-records.get_kyc_profile]: TOOL_TIMEOUT")
    assert not is_refusal_note("KYC unavailable for ACC-X: TOOL_TIMEOUT")


def test_finish_only_window_leaves_a_repair_turn() -> None:
    from src.agent.loop import _select_turn_tools

    tools = [{"function": {"name": "get_kyc_profile"}}, {"function": {"name": "finish"}}]
    msgs: list[dict[str, Any]] = []
    assert _select_turn_tools(9, 12, tools, msgs) == tools and msgs == []
    assert [t["function"]["name"] for t in _select_turn_tools(10, 12, tools, msgs)] == ["finish"]
    assert len(msgs) == 1 and "kept for repairing" in msgs[0]["content"]
    assert [t["function"]["name"] for t in _select_turn_tools(11, 12, tools, msgs)] == ["finish"]
    assert len(msgs) == 1, "the notice is given once"


def test_nested_tool_figures_are_grounded_but_invented_ones_are_not() -> None:
    ws, registry = _negative_retention_ws("Aggregate root outflow INR 436953.81 [CALC-AGG].")
    registry["CALC-AGG"] = {"accounts": ["A"], "aggregate_root_flow": {"aggregate_outflow_inr": "436953.81"}}
    codes = [d.code for d in verify_worksheet(ws, registry).discrepancies if "AMOUNT" in d.code]
    assert codes == []
    ws2, registry2 = _negative_retention_ws("Aggregate root outflow INR 436999.00 [CALC-AGG].")
    registry2["CALC-AGG"] = registry["CALC-AGG"]
    assert [d.code for d in verify_worksheet(ws2, registry2).discrepancies if "AMOUNT" in d.code]
