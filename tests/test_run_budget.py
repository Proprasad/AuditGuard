"""Per-run spending cap for evaluations (eval/run_budget.py): no case starts that could take the run past its cap."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from eval import run_eval
from eval.run_budget import RunBudgetExceeded, RunCostGuard
from src.config import get_policy
from src.llm.client import LLMClientError


def test_guard_reserves_the_worst_case_of_every_case_in_flight() -> None:
    g = RunCostGuard(Decimal("0.35"), Decimal("0.15"))
    assert g.try_start() and g.try_start()  # 0 + 2 x 0.15 = 0.30 <= 0.35
    assert not g.try_start(), "a third worst case (0.45) would pass the cap"
    g.finish("0.02")
    g.finish(None)  # unknown cost books the worst case
    assert g.spent == Decimal("0.17") and g.in_flight == 0
    assert g.try_start() and not g.try_start()
    with pytest.raises(RunBudgetExceeded, match=r"\$0.35") as err:
        g.raise_if_skipped()
    assert isinstance(err.value, LLMClientError), "stops the run through the provider-abort path (resumable)"


def test_default_cap_comes_from_config() -> None:
    assert get_policy().budgets.max_cost_usd_per_run == Decimal("3.000000")
    guard = run_eval._run_cost_guard({}, None)
    assert guard.cap == Decimal("3.000000") and guard.per_case == get_policy().budgets.max_cost_usd_per_case
    assert run_eval._run_cost_guard({"budgets": {"max_cost_usd_per_case": "0.05"}}, 1.5).cap == Decimal("1.5")


def test_matrix_stops_starting_cases_at_the_cap_and_keeps_finished_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []

    async def fake_run_case(rc: dict[str, Any], **_k: Any) -> dict[str, Any]:
        started.append(rc["case_id"])
        return {"case_id": rc["case_id"], "cost_usd": 0.10}

    monkeypatch.setattr(run_eval, "run_case", fake_run_case)
    monkeypatch.setattr(run_eval, "score_case", lambda *_a, **_k: {"correct": True})
    cases = [{"case_id": f"CASE-CAP-{i}"} for i in range(5)]
    gold = [{"gold_disposition": "close_benign", "expected_replan_required": False,
             "acceptable_dispositions": ["close_benign"]} for _ in cases]
    guard = RunCostGuard(Decimal("0.25"), Decimal("0.10"))
    with pytest.raises(RunBudgetExceeded):
        asyncio.run(run_eval._execute_matrix_spec(
            label="c1_single", spec_kwargs={"mode": "c1_single"}, redacted_cases=cases, gold_records=gold,
            eff_repeats=1, base_seed=42, concurrency=1, persist_eval=False, llm_mode_str="live", shared_llm=None,
            run_id="cap-test", cases_out_dir=tmp_path, guard=guard,
        ))
    assert len(started) == 2 and guard.spent == Decimal("0.20") and guard.skipped == 3
    assert len(list(tmp_path.rglob("*.json"))) == 2, "finished cases are saved, so --resume continues from them"


def test_deterministic_modes_are_never_capped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_case(rc: dict[str, Any], **_k: Any) -> dict[str, Any]:
        return {"case_id": rc["case_id"], "cost_usd": 0.0}

    monkeypatch.setattr(run_eval, "run_case", fake_run_case)
    monkeypatch.setattr(run_eval, "score_case", lambda *_a, **_k: {"correct": True})
    monkeypatch.setattr(run_eval, "aggregate_mode_metrics", lambda runs, *_a, **_k: {"n": len(runs[0])})
    cases = [{"case_id": f"CASE-DET-{i}"} for i in range(3)]
    gold = [{"gold_disposition": "close_benign", "expected_replan_required": False,
             "acceptable_dispositions": ["close_benign"]} for _ in cases]
    agg, _ = asyncio.run(run_eval._execute_matrix_spec(
        label="c0_fixed", spec_kwargs={"mode": "c0_fixed"}, redacted_cases=cases, gold_records=gold,
        eff_repeats=1, base_seed=42, concurrency=1, persist_eval=False, llm_mode_str="offline", shared_llm=None,
        run_id="det-test", cases_out_dir=tmp_path, guard=RunCostGuard(Decimal("0"), Decimal("0.15")),
    ))
    assert agg["n"] == 3
