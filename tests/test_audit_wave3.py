"""Audit Wave 3: missing adversarial / edge tests (report §7) and Wave 3 fixes."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

# --------------------------------------------------------------------------- concurrency: no state bleed


@pytest.mark.asyncio
async def test_concurrent_investigations_keep_registries_and_ledgers_disjoint(isolated_operational_db: Any) -> None:
    from src.agent.graph import run_graph
    from src.api.deps import alert_from_db

    alert_ids = ["ALT-2026-0001", "ALT-2026-0002", "ALT-2026-0007", "ALT-2026-0008", "ALT-2026-0412"]
    alerts = [alert_from_db(a) for a in alert_ids]
    states = await asyncio.gather(
        *(run_graph(alert=a, mode="rule_engine", thread_id=f"thr-par-{i}") for i, a in enumerate(alerts))
    )
    solo = await run_graph(alert=alerts[0], mode="rule_engine", thread_id="thr-solo-0")

    for alert, st in zip(alerts, states, strict=True):
        assert st.worksheet is not None and st.worksheet.alert_id == alert.alert_id
        txs = [v for k, v in st.evidence_registry.items() if k.startswith("TXN-")]
        accounts = {str(t.get("sender_account")) for t in txs} | {str(t.get("receiver_account")) for t in txs}
        assert alert.root_account in accounts, "each registry is built from its own alert's network"
    roots = [a.root_account for a in alerts]
    for i, st in enumerate(states):
        foreign = set(roots) - {roots[i]}
        txs = [v for k, v in st.evidence_registry.items() if k.startswith("TXN-")]
        touched = {str(t.get("sender_account")) for t in txs} | {str(t.get("receiver_account")) for t in txs}
        assert not (touched & foreign), f"thread {i} saw another alert's root account"
    # A concurrent run must produce exactly what the same run produces alone (ledger, registry, disposition).
    assert states[0].tool_calls_used == solo.tool_calls_used
    assert set(states[0].evidence_registry) == set(solo.evidence_registry)
    assert states[0].worksheet is not None and solo.worksheet is not None
    assert states[0].worksheet.recommended_disposition == solo.worksheet.recommended_disposition


# --------------------------------------------------------------------------- kill-and-resume at every LLM C2 stage


def _c2_fake(shared: dict[str, int]) -> Any:
    import json

    from tests.fakes import FakeLLM, make_text_turn, make_tool_turn

    plan = json.dumps({"steps": ["trace", "kyc", "reg", "critic"], "handoffs": [
        {"task_id": "HO-FLOW", "target_agent": "flow_tracer", "objective": "scan", "allowed_tool_budget": 4},
        {"task_id": "HO-BENIGN", "target_agent": "benign_investigator", "objective": "kyc", "allowed_tool_budget": 3},
        {"task_id": "HO-REG", "target_agent": "regulatory_analyst", "objective": "reg", "allowed_tool_budget": 2},
        {"task_id": "HO-CRITIC", "target_agent": "reporter_critic", "objective": "draft", "allowed_tool_budget": 2},
    ]})
    yes = json.dumps({"request_replan": True, "time_window_days": 18, "max_hops": 4, "amount_tolerance": "0.15",
                      "reason": "widen the window"})
    no = json.dumps({"request_replan": False, "reason": "enough"})

    def supervisor(messages: list[dict[str, Any]], _tools: Any) -> Any:
        shared["calls"] += 1
        if "request_replan" not in str(messages[-1].get("content", "")):
            return make_text_turn(plan)
        shared["checks"] += 1
        return make_text_turn(yes if shared["checks"] == 1 else no)

    def flow_tracer(messages: list[dict[str, Any]], _tools: Any) -> Any:
        shared["calls"] += 1
        directive = "replan_directive" in str(messages[0].get("content", ""))
        if messages[-1].get("role") == "tool":
            return make_text_turn("done")
        if directive:
            return make_tool_turn(("replan_graph", {"time_window_days": 18, "max_hops": 4,
                                                    "amount_tolerance": "0.15", "reason": "widen"}))
        return make_tool_turn(("get_alert_context", {"alert_id": "ALT-2026-0412"}))

    def other(_messages: list[dict[str, Any]], _tools: Any) -> Any:
        shared["calls"] += 1
        return make_text_turn("nothing further")

    return FakeLLM(role_scripts={
        "C2 Investigation Supervisor": [supervisor] * 30,
        "Specialist `flow_tracer`": [flow_tracer] * 30,
        "Specialist `benign_investigator`": [other] * 30,
        "Specialist `regulatory_analyst`": [other] * 30,
        "Specialist `reporter_critic`": [other] * 30,
    })


C2_LLM_STAGES = [
    "supervisor_plan", "flow_tracer", "parallel_specialists", "hypothesis_evaluation",
    "supervisor_replan_check", "flow_replan",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", C2_LLM_STAGES)
async def test_c2_resumes_after_a_crash_at_each_stage_without_rework(stage: str, isolated_operational_db: Any) -> None:
    from src.agent.graph import run_graph
    from tests.crash import SimulatedCrashInterrupt, crash_after
    from src.models import Alert, RiskLevel

    alert = Alert(alert_id="ALT-2026-0412", rule_name="SCATTER_GATHER_900K", root_account="ACC-IND-1042",
                  total_amount_inr="900000.00", risk_level=RiskLevel.HIGH)
    ref_calls = {"calls": 0, "checks": 0}
    ref = await run_graph(alert=alert, mode="c2_multi", thread_id=f"thr-ref-{stage}", llm_client=_c2_fake(ref_calls))
    assert ref.worksheet is not None and ref.replan_count == 1

    shared = {"calls": 0, "checks": 0}
    tid = f"thr-crash-{stage}"
    with pytest.raises(SimulatedCrashInterrupt):
        await run_graph(
            alert=alert, mode="c2_multi", thread_id=tid, on_node=crash_after(stage), llm_client=_c2_fake(shared)
        )
    resumed = await run_graph(alert=alert, mode="c2_multi", thread_id=tid, resume=True, llm_client=_c2_fake(shared))
    assert resumed.worksheet is not None
    assert shared["calls"] == ref_calls["calls"], "a resumed run must neither repeat nor skip LLM work"
    assert resumed.worksheet.recommended_disposition == ref.worksheet.recommended_disposition
    assert (resumed.replan_count, resumed.replan_attempts) == (ref.replan_count, ref.replan_attempts)
    assert resumed.tool_calls_used == ref.tool_calls_used


# --------------------------------------------------------------------------- S8 honest offline labels


@pytest.mark.asyncio
async def test_offline_c1_c2_say_what_actually_ran(isolated_operational_db: Any) -> None:
    from src.agent.graph import run_graph
    from src.api.deps import alert_from_db

    alert = alert_from_db("ALT-2026-0412")
    labels = {}
    for mode in ("rule_engine", "c1_single", "c2_multi"):
        st = await run_graph(alert=alert, mode=mode, thread_id=f"thr-s8-{mode}", llm_mode="offline")
        assert st.worksheet is not None
        labels[mode] = st.worksheet.investigator_agent
    assert "fallback" not in labels["rule_engine"]
    assert "offline fallback: rule_engine graph, no LLM" in labels["c1_single"]
    assert "offline fallback: deterministic C2 specialists, no LLM" in labels["c2_multi"]


def test_eval_execution_labels_name_the_offline_fallback() -> None:
    from eval.run_eval import execution_label

    assert execution_label("rule_engine", "offline") == "deterministic"
    assert execution_label("c1_single", "offline") == "offline (rule_engine fallback, no LLM)"
    assert execution_label("c2_multi", "offline") == "offline (deterministic C2 specialists, no LLM)"
    assert execution_label("c1_single", "replay") == "replay"


# --------------------------------------------------------------------------- AG-39 JWT hardening + toolbox roles


def _mint(payload: dict[str, Any], alg: str = "HS256", sign: bool = True) -> str:
    import json

    from src.api import auth

    header = auth._b64url_encode(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = auth._b64url_encode(json.dumps(payload).encode())
    sig = auth._sign(f"{header}.{body}") if sign else ""
    return f"{header}.{body}.{sig}"


def _claims(**over: Any) -> dict[str, Any]:
    import time

    from src.api import auth

    base = {"sub": "analyst", "role": "analyst", "jti": "jti-test-0001", "iat": int(time.time()),
            "exp": int(time.time()) + 300, "iss": auth.ISSUER, "aud": auth.AUDIENCE}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


@pytest.mark.parametrize(
    ("token_factory", "reason"),
    [
        (lambda: _mint(_claims(jti=None)), "jti"),
        (lambda: _mint(_claims(jti="")), "jti"),
        (lambda: _mint(_claims(), alg="none", sign=False), "algorithm"),
        (lambda: _mint(_claims())[:-2] + "xx", "signature"),
        (lambda: _mint(_claims(exp=1)), "expired"),
        (lambda: _mint(_claims(aud="someone-else")), "audience"),
        (lambda: _mint(_claims(role="superuser")), "role"),
    ],
)
def test_jwt_rejects_unsafe_tokens(token_factory: Any, reason: str, isolated_operational_db: Any) -> None:
    from src.api.auth import verify_jwt_token

    with pytest.raises(ValueError, match=reason):
        verify_jwt_token(token_factory())


def test_jwt_accepts_a_well_formed_token(isolated_operational_db: Any) -> None:
    from src.api.auth import verify_jwt_token

    assert verify_jwt_token(_mint(_claims()))["sub"] == "analyst"


def test_unknown_toolbox_role_raises_in_c2_instead_of_borrowing_the_writer_box() -> None:
    from src.agent.graph import make_context
    from src.agent.planning import UnknownToolboxRole

    c1 = make_context("c1_single", "thr-box", llm_mode="offline")
    assert c1.box("flow_tracer").role == "c1_single", "single-agent phases run under the agent's own allow-list"
    c2 = make_context("c2_multi", "thr-box2", llm_mode="offline")
    assert c2.box("flow_tracer").role == "flow_tracer"
    assert c2.box("primary").role == "reporter_critic"
    with pytest.raises(UnknownToolboxRole):
        c2.box("flow_tracr")  # a typo must never resolve to the write-capable reporter_critic toolbox


# --------------------------------------------------------------------------- AG-36 no unbounded caches when persisting


def test_persistent_store_keeps_no_in_memory_copies(isolated_operational_db: Any) -> None:
    from src.memory.store import LongTermMemoryStore, ReflexionLesson

    durable = LongTermMemoryStore(persist=True)
    for i in range(5):
        durable.save_case_episode("CUST-X", {"alert_id": f"A{i}", "disposition": "request_info"}, human_approved=True)
        durable.save_entity_profile(f"CUST-{i}", {"last_alert_id": f"A{i}"})
    durable.add_lesson(ReflexionLesson(lesson_id="LES-P", trigger_precondition="p", observed_failure="f",
                                       actionable_rule="r"))
    assert durable._case_episodes == {} and durable._entity_profiles == {}
    assert durable._reflexion_playbook == {}
    assert len(durable.get_case_episodes("CUST-X")) == 5 and durable.get_entity_profile("CUST-3") is not None
    assert [x.lesson_id for x in durable.list_all_lessons()] == ["LES-P"]

    scratch = LongTermMemoryStore(persist=False)
    scratch.save_case_episode("CUST-Y", {"alert_id": "B"}, human_approved=True)
    assert len(scratch.get_case_episodes("CUST-Y")) == 1, "non-persistent stores still work from memory"


# ------------------------------------------------------------------ AG-34 graph-engine accepts bank-records rows


@pytest.mark.asyncio
async def test_graph_engine_accepts_bank_records_transactions_directly(isolated_operational_db: Any) -> None:
    from src.core.adapters import graph_tx_payload
    from src.mcp_servers.client import call_mcp_tool

    raw = await call_mcp_tool("bank-records", "get_account_transactions",
                              {"account_id": "ACC-IND-1042", "days_back": 365, "limit": 200})
    txs = raw["transactions"]
    assert txs and "sender_account" in txs[0]
    direct = await call_mcp_tool("graph-engine", "find_candidate_fund_flows",
                                 {"root_account": "ACC-IND-1042", "transactions": txs})
    adapted = await call_mcp_tool("graph-engine", "find_candidate_fund_flows",
                                  {"root_account": "ACC-IND-1042", "transactions": graph_tx_payload(txs)})
    assert direct.get("status") == "ok", direct
    assert [p["path_id"] for p in direct["paths"]] == [p["path_id"] for p in adapted["paths"]]
    bad = await call_mcp_tool("graph-engine", "find_candidate_fund_flows",
                              {"root_account": "ACC-IND-1042", "transactions": [{**txs[0], "unexpected": 1}]})
    assert bad.get("status") == "error", "unknown fields are still rejected"


# --------------------------------------------------------------------------- AG-31 generated artefacts


def test_graph_exports_are_current() -> None:
    from eval.graph_export import _graphs, render

    for path, text in render(_graphs()).items():
        assert path.read_text(encoding="utf-8") == text, f"{path} is stale: run `python -m eval.graph_export`"


def test_experiment_log_lists_each_run(tmp_path: Any) -> None:
    import json

    from eval.experiment_log import main

    run = tmp_path / "runs" / "e1_demo"
    run.mkdir(parents=True)
    run.joinpath("summary.json").write_text(json.dumps({
        "experiment_id": "E1", "run_id": "e1_demo", "split": "v2_dev", "llm_mode": "offline", "n_cases": 60,
        "repeats": 1, "results": {"rule_engine": {"metrics": {"disposition_accuracy": 0.517,
                                                               "weighted_error_cost": 0.92, "cost_usd": 0.0}}},
    }))
    out = tmp_path / "log.md"
    assert main(["--runs", str(tmp_path / "runs"), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "`e1_demo`" in text and "rule_engine: acc 51.7%, err 0.92" in text
