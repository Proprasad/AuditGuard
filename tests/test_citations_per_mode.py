"""
Audit area 1: in every agent mode, each citation on the worksheet was retrieved in that run (it is in the run's
evidence registry). In the LLM modes the scripted model insists on citing a real corpus passage it never retrieved.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from src.agent.c0_fixed import run_fixed_pipeline
from src.agent.c1_single import run_investigation
from src.agent.c2_multi import run_multi_agent
from src.agent.rule_engine import run_rule_engine
from src.core.verifier import _all_cited_clauses
from src.guardrails.hooks import decode_llm_tool_content
from src.mcp_servers.compliance_kb import get_regulatory_index
from src.models import Alert, InvestigationState, RiskLevel
from tests.fakes import FakeLLM, make_text_turn, make_tool_turn

ALERT = Alert(
    alert_id="ALT-2026-0412",
    rule_name="SCATTER_GATHER_900K",
    root_account="ACC-IND-1042",
    total_amount_inr="900000.00",
    risk_level=RiskLevel.HIGH,
)


def _assert_citations_retrieved(state: InvestigationState) -> list[str]:
    assert state.worksheet is not None
    cited = _all_cited_clauses(state.worksheet.model_dump(mode="json"))
    assert set(cited) <= set(state.evidence_registry), "a citation that was never retrieved in this run"
    return cited


def _not_retrieved(seen: set[str]) -> str:
    return next(c.clause_id for c in get_regulatory_index().clauses if c.clause_id not in seen)


def _finish(evidence_id: str, citation: str) -> Any:
    hyp = {"confidence": "0.5", "evidence_ids": [evidence_id], "regulatory_citations": [citation]}
    return make_tool_turn(("finish", {
        "recommended_disposition": "request_info",
        "confidence_score": "0.5",
        "recommendation_rationale": f"Account {evidence_id} needs counterparty invoices.",
        "suspicious_hypothesis": {"explanation": f"Outbound transfers from {evidence_id}.", **hyp},
        "benign_hypothesis": {"explanation": f"Possible vendor settlement from {evidence_id}.", **hyp},
        "missing_evidence": ["Counterparty invoices"],
        "regulatory_citations": [citation],
    }))


@pytest.mark.parametrize("run", [run_fixed_pipeline, run_rule_engine, run_investigation, run_multi_agent])
async def test_deterministic_runs_cite_only_retrieved_passages(
    run: Callable[..., Awaitable[InvestigationState]],
) -> None:
    """C0, rule_engine, and the offline fallbacks of C1 and C2."""
    assert _assert_citations_retrieved(await run(ALERT)), "the run cites at least one passage"


async def test_c1_llm_cannot_cite_a_passage_it_never_retrieved() -> None:
    attempted: list[str] = []

    def rogue(messages: list[dict[str, Any]], _: Any) -> Any:
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        out = {str(m["name"]): decode_llm_tool_content(str(m["content"])) for m in tool_msgs}
        seen = {c["clause_id"] for c in out["search_regulations"]["clauses"]}
        attempted.append(_not_retrieved(seen))
        return _finish(out["get_kyc_profile"]["evidence_id"], attempted[-1])

    fake = FakeLLM([
        make_tool_turn(("get_alert_context", {"alert_id": "ALT-2026-0412"}),
                       ("get_kyc_profile", {"account_id": "ACC-IND-1042"}),
                       ("search_regulations", {"query": "scatter gather layering red flags", "top_k": 3})),
        rogue, rogue, rogue,
    ])
    state = await run_investigation(ALERT, llm_client=fake)
    cited = _assert_citations_retrieved(state)
    assert attempted and not set(attempted) & set(cited), "the unretrieved citation never reaches the worksheet"


async def test_c2_llm_cannot_cite_a_passage_it_never_retrieved() -> None:
    attempted: list[str] = []
    plan = {"steps": ["Trace", "Check", "Draft"], "handoffs": [
        {"task_id": f"HO-{i}", "target_agent": a, "objective": "work", "allowed_tool_budget": 3}
        for i, a in enumerate(("flow_tracer", "benign_investigator", "regulatory_analyst", "reporter_critic"))]}

    def rogue(messages: list[dict[str, Any]], _: Any) -> Any:
        blob = messages[0]["content"].split("Current Investigation Context:\n", 1)[1].rsplit("\nUse your", 1)[0]
        known = set(json.loads(blob)["known_evidence_ids"])
        attempted.append(_not_retrieved(known))
        return _finish(next(x for x in sorted(known) if x.startswith("KYC-")), attempted[-1])

    fake = FakeLLM(role_scripts={
        "C2 Investigation Supervisor": [make_text_turn(json.dumps(plan)), make_text_turn('{"request_replan": false}')],
        "Specialist `flow_tracer`": [
            make_tool_turn(("get_alert_context", {"alert_id": "ALT-2026-0412"})),
            make_tool_turn(("find_candidate_fund_flows", {"root_account": "ACC-IND-1042"})), make_text_turn("traced")],
        "Specialist `benign_investigator`": [
            make_tool_turn(("get_kyc_profile", {"account_id": "ACC-IND-1042"})), make_text_turn("checked")],
        "Specialist `regulatory_analyst`": [
            make_tool_turn(("search_regulations", {"query": "scatter gather layering", "top_k": 3})),
            make_text_turn("found")],
        "Specialist `reporter_critic`": [rogue, rogue, rogue],
    })
    state = await run_multi_agent(ALERT, llm_client=fake)
    cited = _assert_citations_retrieved(state)
    assert attempted and not set(attempted) & set(cited), "the unretrieved citation never reaches the worksheet"
