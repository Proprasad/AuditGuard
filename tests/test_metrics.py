"""
Audit Wave 1, area 6: metrics for cost, latency, errors, guardrails and the graph.

Every metric the dashboards and alerts read is produced here by the code path that owns it (never set by hand), cost
and tokens equal the `BudgetLedger` and the trace, and histogram quantiles match the evaluation report's percentiles
within bucket resolution.
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
import math
from pathlib import Path
import re
from typing import Any

import httpx
from prometheus_client import REGISTRY
import pytest
import yaml

from src.agent.tooling import GuardedToolbox
from src.config import get_policy, settings
from src.observability import case_metrics, tracing
from src.observability.metrics import RUN_BUCKETS
from tests.test_tracing import _client, _completion


def _value(name: str, **labels: str) -> float:
    return float(REGISTRY.get_sample_value(name, labels) or 0.0)


def _total(name: str, **labels: str) -> float:
    """Sum over every series of `name` whose labels include `labels`."""
    return sum(s.value for metric in REGISTRY.collect() for s in metric.samples
               if s.name == name and labels.items() <= s.labels.items())


@pytest.fixture
def case_log() -> Iterator[list[tuple[str, dict[str, Any]]]]:
    records: list[tuple[str, dict[str, Any]]] = []
    case_metrics.set_case_log_sink(lambda event, _msg, _level, fields: records.append((event, fields)))
    yield records
    case_metrics.set_case_log_sink(None)


async def _run(mode: str, thread_id: str, **kw: Any) -> Any:
    from src.agent.graph import run_graph
    from src.api.deps import alert_from_db

    return await run_graph(alert=alert_from_db("ALT-2026-0412"), mode=mode, thread_id=thread_id, **kw)


# ── Cost ────────────────────────────────────────────────────────────────────────────────────────────────────────────
async def test_case_cost_and_tokens_equal_the_budget_ledger_and_the_trace(monkeypatch: Any) -> None:
    policy = get_policy()
    model = policy.model_for("c2_supervisor").model_id
    monkeypatch.setitem(policy.pricing, model, policy.pricing["default"])  # the default models are local and cost 0
    names = ("auditguard_llm_cost_usd_total", "auditguard_llm_tokens_total", "auditguard_case_cost_usd_sum")
    before = [_total(names[0], mode="c2_multi"), _total(names[1], model=model), _total(names[2], mode="c2_multi")]
    llm = _client([httpx.Response(200, json={**_completion("done", prompt=3210, completion=120), "model": model})])
    state = await _run("c2_multi", "thr-metrics-cost", llm_client=llm)
    after = [_total(names[0], mode="c2_multi"), _total(names[1], model=model), _total(names[2], mode="c2_multi")]
    cost, tokens, case_cost = (a - b for a, b in zip(after, before, strict=True))
    assert state.estimated_cost_usd > 0 and state.total_tokens_used > 0
    assert math.isclose(cost, float(state.estimated_cost_usd), rel_tol=1e-9)
    assert math.isclose(case_cost, float(state.estimated_cost_usd), rel_tol=1e-9)
    assert tokens == state.total_tokens_used
    assert _total("auditguard_llm_latency_seconds_count", model=model, role="flow_tracer") >= 1


# ── Latency ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _quantile_bucket(deltas: dict[float, float], q: float) -> tuple[float, float]:
    """The bucket `histogram_quantile` interpolates in: (lower, upper)."""
    total, lower = max(deltas.values()), 0.0
    for upper in sorted(deltas):
        if deltas[upper] >= q * total:
            return lower, upper
        lower = upper
    raise AssertionError("no bucket holds the quantile")


async def test_dashboard_percentiles_match_the_evaluation_report() -> None:
    import time

    from eval.stats import percentile

    def buckets() -> dict[float, float]:
        return {b: _value("auditguard_investigation_latency_seconds_bucket", mode="rule_engine",
                          le=str(float(b))) for b in RUN_BUCKETS}

    before, latencies = buckets(), []
    for i in range(6):
        t0 = time.perf_counter()
        await _run("rule_engine", f"thr-metrics-lat-{i}")
        latencies.append(time.perf_counter() - t0)
    deltas = {b: v - before[b] for b, v in buckets().items()}
    for q in (0.5, 0.95):
        lower, upper = _quantile_bucket(deltas, q)
        # The report times the whole call (a little more than the run span): allow the neighbouring bucket edge.
        assert lower <= percentile(latencies, q * 100) <= upper * 1.5 + 0.05, (q, latencies, deltas)


async def test_retrieval_latency_is_labelled_by_ranking_backend() -> None:
    name = "auditguard_retrieval_latency_seconds_count"
    before = _value(name, backend="cross-encoder")
    await GuardedToolbox("c1_single", get_policy().new_ledger(), "thr-ret").call(
        "compliance-kb", "search_regulations", {"query": "structuring of cash deposits below the reporting threshold"})
    assert _value(name, backend="cross-encoder") == before + 1, "ranked by the MiniLM cross-encoder, no fallback"


# ── Errors ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("response", "reason"), [
    (httpx.Response(429), "rate_limit"), (httpx.Response(500), "http_error"),
    (httpx.ReadTimeout("slow"), "timeout"), (httpx.ConnectError("refused"), "unavailable"),
])
async def test_llm_failures_are_counted_by_reason(response: Any, reason: str) -> None:
    from src.llm.client import LLMClient

    def handler(_req: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    llm = LLMClient(mode="live", base_url="http://llm.test/v1", api_key="k", transport=httpx.MockTransport(handler),
                    backoff_base_s=0.0, max_retries=1)
    before = _value("auditguard_llm_errors_total", model="err-model", reason=reason)
    with pytest.raises(Exception):  # noqa: B017 - the metric is what is asserted
        await llm.chat([{"role": "user", "content": "x"}], model="err-model")
    assert _value("auditguard_llm_errors_total", model="err-model", reason=reason) == before + 1


async def test_truncated_and_invalid_llm_output_are_errors_too() -> None:
    bad_call = {"id": "c1", "type": "function", "function": {"name": "finish", "arguments": "{not json"}}
    body = _completion("partial", finish="length")
    body["choices"][0]["message"]["tool_calls"] = [bad_call]
    before = {r: _value("auditguard_llm_errors_total", model="bad-model", reason=r) for r in ("truncated",
                                                                                              "invalid_json")}
    await _client([httpx.Response(200, json=body)]).chat([{"role": "user", "content": "x"}], model="bad-model")
    for reason, value in before.items():
        assert _value("auditguard_llm_errors_total", model="bad-model", reason=reason) == value + 1, reason


async def test_a_stopped_mcp_server_raises_the_tool_error_counter(monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "mcp_transport", "http")
    # nothing listens on port 9: a stopped container (settings is read at import, so patch it, not the env var;
    # otherwise a running Compose stack on 8010 answers and the test does not see a stopped server)
    monkeypatch.setattr(settings, "mcp_compliance_kb_port", 9)
    labels = {"server": "compliance-kb", "tool": "get_clause_by_id", "reason": "mcp_down"}
    before = _value("auditguard_tool_errors_total", **labels)
    res = await GuardedToolbox("c1_single", get_policy().new_ledger(), "thr-down").call(
        "compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S3-P01"})
    assert res["error_code"] == "MCP_UNAVAILABLE"
    assert _value("auditguard_tool_errors_total", **labels) == before + 1


async def test_hook_denials_are_kept_apart_from_failures_and_invented_tools_share_one_label() -> None:
    box = GuardedToolbox("benign_investigator", get_policy().new_ledger(), "thr-deny")
    denied = {"server": "graph-engine", "tool": "find_candidate_fund_flows", "reason": "hook_denied"}
    before = _value("auditguard_tool_errors_total", **denied)
    rbac = _value("auditguard_guardrail_events_total", layer="rbac", decision="denied")
    await box.call("graph-engine", "find_candidate_fund_flows", {})
    await box.call("bank-records", "drop_all_tables_9f3", {})
    assert _value("auditguard_tool_errors_total", **denied) == before + 1
    assert _value("auditguard_guardrail_events_total", layer="rbac", decision="denied") == rbac + 2
    assert _total("auditguard_tool_errors_total", tool="drop_all_tables_9f3") == 0
    assert _total("auditguard_tool_errors_total", tool="unknown") >= 1


# ── Investigations, graph, verifier ─────────────────────────────────────────────────────────────────────────────────
async def test_offline_fallback_is_its_own_outcome_never_completed() -> None:
    name = "auditguard_investigations_total"
    before = (_total(name, mode="c2_multi", outcome="offline_fallback"),
              _total(name, mode="c2_multi", outcome="completed"))
    await _run("c2_multi", "thr-metrics-offline", llm_mode="offline")
    assert _total(name, mode="c2_multi", outcome="offline_fallback") == before[0] + 1
    assert _total(name, mode="c2_multi", outcome="completed") == before[1]


async def test_failed_and_timed_out_runs_are_counted(monkeypatch: Any) -> None:
    from src.agent import nodes

    for exc, outcome in ((RuntimeError("boom"), "failed"), (httpx.ReadTimeout("slow"), "timed_out")):
        async def broken(*_a: Any, _exc: Exception = exc) -> dict[str, Any]:
            raise _exc

        monkeypatch.setattr(nodes, "plan_node", broken)
        before = _total("auditguard_investigations_total", mode="rule_engine", outcome=outcome)
        with pytest.raises(type(exc)):
            await _run("rule_engine", f"thr-metrics-{outcome}")
        assert _total("auditguard_investigations_total", mode="rule_engine", outcome=outcome) == before + 1


@pytest.mark.parametrize(("note", "outcome"), [
    ("Forced finish (INSUFFICIENT_DATA): max_turns (8) reached without finish", "budget_exhausted"),
    ("Forced finish (INSUFFICIENT_DATA): cost budget: the next LLM call's worst-case cost", "budget_exhausted"),
    ("Forced finish (INSUFFICIENT_DATA): assistant stopped without calling finish", "failed"),
    ("registry lookup unavailable", "completed"),
])
def test_forced_finishes_are_not_completed(note: str, outcome: str) -> None:
    from types import SimpleNamespace

    ws = SimpleNamespace(degraded_evidence=[note])
    state = SimpleNamespace(error=None, reasoning_mode="llm_tool_loop", degraded_evidence=[], worksheet=ws)
    assert case_metrics.run_outcome("c1_single", state) == outcome


async def test_nodes_transitions_and_verifier_checks_are_counted_and_shipped_per_case(case_log: list[Any]) -> None:
    edge = {"mode": "rule_engine", "source": "plan", "target": "gather_evidence"}
    start = {"mode": "rule_engine", "source": "START", "target": "plan"}
    runs = {"mode": "rule_engine", "node": "human_gate", "status": "interrupted"}
    before = (_value("auditguard_graph_transitions_total", **edge),
              _value("auditguard_graph_transitions_total", **start),
              _value("auditguard_graph_node_runs_total", **runs))
    checks = _value("auditguard_verifier_checks_total", check="citations_exist", status="passed")
    await _run("rule_engine", "thr-metrics-graph")
    assert _value("auditguard_graph_transitions_total", **edge) == before[0] + 1
    assert _value("auditguard_graph_transitions_total", **start) == before[1] + 1
    assert _value("auditguard_graph_node_runs_total", **runs) == before[2] + 1
    assert _value("auditguard_verifier_checks_total", check="citations_exist", status="passed") > checks
    events = {e for e, _ in case_log}
    assert {"graph_node", "tool_call", "verifier", "run"} <= events
    assert {f["thread_id"] for _, f in case_log} == {"thr-metrics-graph"}, "one case, followed by its thread id"


def test_approvals_are_counted_and_the_case_shows_its_graph_path(client: Any, auth: Any) -> None:
    analyst, senior = auth("analyst"), auth("senior_reviewer")
    tid = client.post("/api/v1/investigations/run", json={"alert_id": "ALT-2026-0412", "mode": "c1_single"},
                      headers=analyst).json()["thread_id"]
    scrape = client.get("/metrics").text
    assert "auditguard_pending_approvals 1.0" in scrape and "auditguard_oldest_pending_approval_seconds" in scrape
    assert 'auditguard_alert_threshold{name="approval_pending_seconds"} 900.0' in scrape
    refused, done = (_value("auditguard_approvals_total", action=a) for a in ("approve_refused", "approve"))
    url = f"/api/v1/investigations/{tid}/decision"
    appr = client.post(f"{url}/prepare", headers=senior).json()
    body = {"action": "approve", "approved_hash": "0" * 64, "approval_token": appr["approval_token"], "notes": "ok"}
    assert client.post(url, headers=senior, json=body).status_code == 403
    assert client.post(url, headers=senior, json={**body, "approved_hash": appr["approved_hash"]}).status_code == 200
    assert _value("auditguard_approvals_total", action="approve_refused") == refused + 1
    assert _value("auditguard_approvals_total", action="approve") == done + 1
    path = client.get(f"/api/v1/investigations/{tid}/state", headers=analyst).json()["graph_path"]
    assert path[0] == {"node": "plan", "kind": "node"}
    assert [p["kind"] for p in path[-2:]] == ["gate", "commit"]
    assert "auditguard_pending_approvals 0.0" in client.get("/metrics").text


def test_no_case_identifier_is_ever_a_metric_label() -> None:
    labels = {k for metric in REGISTRY.collect() if metric.name.startswith("auditguard_") for s in metric.samples
              for k in s.labels}
    assert not labels & {"thread_id", "case_id", "alert_id", "customer_id", "account_id", "trace_id"}, labels


async def test_mcp_servers_expose_metrics_under_the_scrape_token(monkeypatch: Any) -> None:
    from pydantic import SecretStr

    from src.mcp_servers.compliance_kb import mcp
    from src.mcp_servers.http_auth import build_authenticated_mcp_app

    transport = httpx.ASGITransport(app=build_authenticated_mcp_app(mcp))  # type: ignore[arg-type]
    monkeypatch.setattr(settings, "metrics_token", SecretStr("scrape-me"))
    async with httpx.AsyncClient(transport=transport, base_url="http://mcp.test") as http:
        assert (await http.get("/metrics")).status_code == 401
        ok = await http.get("/metrics", headers={"Authorization": "Bearer scrape-me"})
        assert ok.status_code == 200 and "auditguard_retrieval_backend_total" in ok.text
        assert (await http.post("/mcp", headers={"Authorization": "Bearer scrape-me"})).status_code == 401


def test_threshold_config_matches_the_budget_and_token_ttl() -> None:
    from src.api.metrics import alert_config

    t = alert_config().thresholds
    assert t["case_cost_usd"] == Decimal(str(get_policy().budgets.max_cost_usd_per_case))
    assert t["approval_pending_seconds"] == 900


def test_metrics_do_not_depend_on_a_trace_exporter() -> None:
    assert settings.tracing_exporter == "none"
    before = _total("auditguard_llm_calls_total", model="plain")
    with tracing.llm_span(model="plain", llm_mode="live", messages=[]):
        pass
    assert _total("auditguard_llm_calls_total", model="plain") == before + 1


# ── Dashboards and alert rules stay in step with the code ───────────────────────────────────────────────────────────
def _known_series() -> set[str]:
    import src.api.metrics  # noqa: F401 - registers the API metrics
    import src.mcp_servers.compliance_kb  # noqa: F401

    names = {metric.name for metric in REGISTRY.collect()}
    return {n + suffix for n in names for suffix in ("", "_total", "_bucket", "_sum", "_count")}


def test_every_metric_a_dashboard_or_alert_reads_exists() -> None:
    files = [Path("monitoring/alerts.yml"), *Path("monitoring/grafana/dashboards").glob("*.json")]
    for path in files:
        used = set(re.findall(r"auditguard_[a-z_]+", path.read_text(encoding="utf-8"))) - {"auditguard_alerts"}
        assert used <= _known_series(), (path, used - _known_series())


def test_every_alert_has_a_severity_a_runbook_line_a_config_threshold_and_a_promtool_test() -> None:
    from src.api.metrics import alert_config

    rules = yaml.safe_load(Path("monitoring/alerts.yml").read_text(encoding="utf-8"))["groups"][0]["rules"]
    tests = Path("monitoring/alerts_test.yml").read_text(encoding="utf-8")
    thresholds = alert_config().thresholds
    used: set[str] = set()
    for rule in rules:
        assert rule["labels"]["severity"] in ("warning", "critical") and rule["annotations"]["runbook"], rule["alert"]
        assert f'alertname="{rule["alert"]}",alertstate="firing"' in tests, rule["alert"]
        names = set(re.findall(r'auditguard_alert_threshold\{name="(\w+)"\}', rule["expr"]))
        assert names or rule["alert"] == "ScrapeTargetDown", "thresholds come from config/alerts.yaml"
        used |= names
    assert used == set(thresholds)
    for name, value in re.findall(r'threshold\{name="(\w+)"\}\'\n\s+values: \'([\d.]+)x60', tests):
        assert Decimal(value) == thresholds[name], name
