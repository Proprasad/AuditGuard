"""Audit V2 Wave 2 regression tests (finding IDs refer to docs/audit/AUDIT_REPORT_V2.md).

AG2-05 / AG2-06 (PostgreSQL read-only sessions and pool reset) live in `tests/test_postgres_live.py`.
"""

from __future__ import annotations

from decimal import Decimal
import threading
from typing import Any

import pytest

from src.agent import tooling
from src.agent.graph import make_context, run_graph
from src.config import get_policy
from src.models import FundFlowPath, InvestigationState
from tests.fakes import FakeLLM, make_text_turn

ALERT_ID = "ALT-2026-0412"


def _alert() -> Any:
    from src.api.deps import alert_from_db

    return alert_from_db(ALERT_ID)


# --------------------------------------------------------------------------- AG2-10 pre-call cost reservation


def test_ledger_reservations_stop_concurrent_calls_overshooting_the_cap() -> None:
    ledger = get_policy().new_ledger()
    cap = ledger.budgets.max_cost_usd_per_case
    big = (cap * Decimal("0.6")).quantize(Decimal("0.000001"))
    assert ledger.try_reserve_llm(big).allowed
    assert not ledger.try_reserve_llm(big).allowed, "a second in-flight call must see the first reservation"
    ledger.release_llm_reservation(big)
    assert ledger.try_reserve_llm(big).allowed


@pytest.mark.asyncio
async def test_budgeted_chat_never_sends_a_call_that_could_exceed_the_cap(isolated_operational_db: Any) -> None:
    from src.agent.llm_budget import budgeted_chat

    ctx = make_context("c1_single", "thr-ag210")
    cap = ctx.policy.budgets.max_cost_usd_per_case
    ctx.ledger.preload(cost_usd=cap - Decimal("0.000100"))  # $0.0001 left; a 2048-token completion costs more
    fake = FakeLLM([make_text_turn("should never be sent")])
    resp = await budgeted_chat(
        ctx,
        fake,
        [{"role": "user", "content": "hello"}],
        model="openai/gpt-5-mini",
        temperature=Decimal("0.1"),
        max_tokens=2048,
    )
    assert resp is None and fake.calls == []
    assert ctx.ledger.cost_usd == cap - Decimal("0.000100")


# --------------------------------------------------------------------------- AG2-11 one price table


def test_prices_come_only_from_config() -> None:
    from src.llm import cost

    assert not hasattr(cost, "MODEL_PRICING_PER_MILLION_USD")
    policy = get_policy()
    assert cost.get_model_rates_per_million("openai/gpt-5-mini") == (Decimal("0.25"), Decimal("2.00"))
    for model in ("openai/gpt-5-mini", "unlisted/model-x"):
        assert cost.compute_call_cost_usd(model, 1234, 567) == policy.estimate_cost_usd(model, 1234, 567)


# --------------------------------------------------------------------------- AG2-12 labelled supervisor fallback


@pytest.mark.asyncio
async def test_supervisor_plan_fallback_is_labelled(isolated_operational_db: Any) -> None:
    from src.agent.c2_loop import _supervisor_plan

    alert = _alert()
    ctx = make_context("c2_multi", "thr-ag212")
    state = InvestigationState(thread_id="thr-ag212", alert=alert)
    _, handoffs, routing = await _supervisor_plan(state, ctx, FakeLLM([make_text_turn("no json here")]), [])
    assert routing.source == "fallback" and "no JSON" in routing.fallback_reason
    assert set(handoffs) == {"flow_tracer", "benign_investigator", "regulatory_analyst", "reporter_critic"}


def test_plan_event_reports_the_fallback() -> None:
    from src.api.services.runner import _node_events

    inv = {"plan": {"steps": ["a"]}, "routing_plan": {"source": "fallback", "fallback_reason": "bad json"}}
    (name, payload), = _node_events("supervisor_plan", inv)
    assert name == "plan_updated" and payload["routing_source"] == "fallback"
    assert payload["routing_fallback_reason"] == "bad json" and "fallback" in payload["message"]


# --------------------------------------------------------------------------- AG2-09 KYC for replan-discovered accounts


def _path(nodes: list[str]) -> FundFlowPath:
    zero = "0.00"
    return FundFlowPath(
        path_id="PATH-AG209",
        nodes=nodes,
        total_outflow_inr=zero,
        total_consolidated_inr=zero,
        net_difference_inr=zero,
        retention_pct=zero,
        hop_count=len(nodes) - 1,
        time_span_days=zero,
        amount_leaked_ratio="0",
    )


@pytest.mark.asyncio
async def test_post_replan_stage_fetches_kyc_for_new_path_accounts(isolated_operational_db: Any) -> None:
    from src.agent.c2_stages import _post_replan_kyc_stage

    alert = _alert()
    known = [a for a in alert.network_accounts if a != alert.root_account][0]
    state = InvestigationState(
        thread_id="thr-ag209",
        alert=alert,
        fund_flow_paths=[_path([alert.root_account, known, "ACC-NOPE-404"])],
        kyc_profiles=[{"account_id": alert.root_account}],
    )
    ctx = make_context("c2_multi", "thr-ag209")
    out = await _post_replan_kyc_stage(None, state, ctx)  # type: ignore[arg-type]
    accounts = {k["account_id"] for k in out["kyc_profiles"]}
    assert known in accounts, "a newly discovered path account must get a KYC check"
    assert any(d.startswith("KYC unavailable for ACC-NOPE-404: lookup failed") for d in out["degraded_evidence"])
    assert ctx.box("benign_investigator").calls == 2


@pytest.mark.asyncio
async def test_post_replan_stage_records_unchecked_accounts_when_budget_is_reserved(
    isolated_operational_db: Any,
) -> None:
    from src.agent.c2_stages import _post_replan_kyc_stage

    alert = _alert()
    state = InvestigationState(
        thread_id="thr-ag209b",
        alert=alert,
        fund_flow_paths=[_path([alert.root_account, "ACC-NEW-1", "ACC-NEW-2"])],
        kyc_profiles=[{"account_id": alert.root_account}],
    )
    ctx = make_context("c2_multi", "thr-ag209b")
    ctx.ledger.preload(calls=ctx.policy.budgets.max_tool_calls - 2)  # only the critic's reserve is left
    out = await _post_replan_kyc_stage(None, state, ctx)  # type: ignore[arg-type]
    gaps = [d for d in out["degraded_evidence"] if "not checked after the replan" in d]
    assert len(gaps) == 2 and ctx.box("benign_investigator").calls == 0


def test_llm_c2_graph_routes_replan_through_kyc_coverage() -> None:
    from src.agent.graph import build_llm_c2_graph

    ctx = make_context("c2_multi", "thr-ag209c")
    graph = build_llm_c2_graph(ctx, "thr-ag209c", FakeLLM([]))
    edges = {(a, b) for a, b in graph.edges}
    assert ("flow_replan", "post_replan_kyc") in edges and ("post_replan_kyc", "hypothesis_evaluation") in edges
    assert ("flow_replan", "hypothesis_evaluation") not in edges


# --------------------------------------------------------------------------- AG2-15 erasure vs running thread


def test_erasure_is_refused_while_an_investigation_is_running(client: Any, auth: Any) -> None:
    from src.api.services import runner
    from src.api.services.erasure import ErasureBlocked, erase_customer
    from src.api.services.approval import _customer_for_alert

    alert = _alert()
    customer_id = _customer_for_alert(alert.alert_id)
    assert customer_id
    runner.register_thread(alert, "c1_single", "analyst")  # status 'running'
    with pytest.raises(ErasureBlocked):
        erase_customer(customer_id, "admin")
    resp = client.delete(f"/api/v1/memory/{customer_id}", headers=auth("senior_reviewer"))
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "ERASURE_BLOCKED_ACTIVE_RUN"


# --------------------------------------------------------------------------- AG2-19 one case per alert


def test_new_investigation_of_a_dispositioned_alert_is_refused_at_intake(client: Any, auth: Any) -> None:
    analyst, reviewer = auth("analyst"), auth("senior_reviewer")
    tid = client.post(
        "/api/v1/investigations/run", json={"alert_id": ALERT_ID, "mode": "c1_single"}, headers=analyst
    ).json()["thread_id"]
    appr = client.post(f"/api/v1/investigations/{tid}/decision/prepare", headers=reviewer).json()
    ok = client.post(
        f"/api/v1/investigations/{tid}/decision",
        headers=reviewer,
        json={"action": "approve", "approved_hash": appr["approved_hash"], "approval_token": appr["approval_token"]},
    )
    assert ok.status_code == 200, ok.text
    for route in ("/api/v1/investigations", "/api/v1/investigations/run"):
        again = client.post(route, json={"alert_id": ALERT_ID, "mode": "c0_fixed"}, headers=analyst)
        assert again.status_code == 409, again.text
        assert again.json()["detail"]["code"] == "ALERT_ALREADY_DISPOSITIONED"


# --------------------------------------------------------------------------- AG2-17 no sync DB on the event loop


@pytest.mark.asyncio
async def test_runtime_llm_switch_is_read_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch, isolated_operational_db: Any
) -> None:
    from src.agent import graph

    loop_thread = threading.get_ident()
    seen: list[int] = []

    def spy() -> bool:
        seen.append(threading.get_ident())
        return False

    monkeypatch.setattr(graph, "is_live_llm_active", spy)
    st = await run_graph(alert=_alert(), mode="c1_single", thread_id="thr-ag217")
    assert st.worksheet is not None
    assert seen and all(t != loop_thread for t in seen)


# --------------------------------------------------------------------------- AG2-08 telemetry from real outcomes


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["rule_engine", "c2_multi", "c0_fixed"])
async def test_tool_failures_show_in_workflow_and_agent_status(
    mode: str, monkeypatch: pytest.MonkeyPatch, isolated_operational_db: Any
) -> None:
    real_call = tooling.call_mcp_tool

    async def kyc_down(server: str, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        if server == "bank-records" and tool == "get_kyc_profile":
            return {"status": "error", "error_code": "MCP_TIMEOUT", "message": "timed out"}
        return await real_call(server, tool, params)

    monkeypatch.setattr(tooling, "call_mcp_tool", kyc_down)
    st = await run_graph(alert=_alert(), mode=mode, thread_id=f"thr-ag208-{mode}", llm_mode="offline")
    step3 = next(s for s in st.workflow_steps if s["step"] == 3)
    assert step3["status"] == "degraded"
    errored = {r["agent_id"]: r["status"] for r in st.agent_runs}
    if mode == "c2_multi":
        assert errored["benign_investigator"] == "completed_with_errors"
        assert errored["regulatory_analyst"] == "completed"
    else:
        assert set(errored.values()) == {"completed_with_errors"}
    verif = next(s for s in st.workflow_steps if s["step"] == 5)
    expected = "failed" if st.worksheet and st.worksheet.verification_status == "failed" else "completed"
    assert verif["status"] == expected


def test_status_helpers() -> None:
    from src.agent.telemetry import agent_status, step_status

    assert step_status() == "completed"
    assert step_status(degraded=True) == "degraded"
    assert step_status(failed=True, degraded=True) == "failed"
    assert agent_status(0) == "completed" and agent_status(2) == "completed_with_errors"


@pytest.mark.asyncio
async def test_agent_runs_carry_real_node_start_times(isolated_operational_db: Any) -> None:
    st = await run_graph(alert=_alert(), mode="c2_multi", thread_id="thr-ag208-times", llm_mode="offline")
    starts = {r["agent_id"]: r["started_at"] for r in st.agent_runs}
    assert starts["flow_tracer"] < starts["benign_investigator"] <= starts["reporter_critic"]
