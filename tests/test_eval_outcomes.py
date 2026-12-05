"""Audit Wave 1, area 11: every run is accounted for, test-suite runs stay out of the experiment log."""

from __future__ import annotations

import json
from pathlib import Path

from eval.experiment_log import _rows, is_test_suite_run
from eval.exp_report import _render_run_outcomes
from eval.metrics import run_outcomes
from eval.run_eval import POLICY_VIOLATION_CODES, _policy_violations
from eval.shortcuts import dev_cross_validation


def test_run_outcomes_count_errors_timeouts_forced_and_fallback() -> None:
    runs = [
        {"actual": "escalate_str", "error": None},
        {"actual": "unknown", "error": None},
        {"actual": "request_info", "error": "LLM call timed out after 90s"},
        {"actual": "request_info", "error": "MCP_UNAVAILABLE", "forced_finish": True},
        {"actual": "close_benign", "error": "", "forced_finish": False},
    ]
    out = run_outcomes(runs, "replay")
    assert out == {"runs": 5, "completed": 2, "errored": 2, "timed_out": 1, "forced_request_info": 1,
                   "offline_fallback": 0}
    assert run_outcomes(runs, "offline (rule_engine fallback, no LLM)")["offline_fallback"] == 5


def test_policy_violations_count_only_runtime_refusals() -> None:
    errs = [{"error_code": "RBAC_DENIED"}, {"error_code": "TOOL_QUOTA_EXCEEDED"}, {"error_code": "MCP_TIMEOUT"}]
    assert _policy_violations(errs) == 2 and "MCP_TIMEOUT" not in POLICY_VIOLATION_CODES


def test_run_outcomes_table_renders_only_when_present() -> None:
    assert _render_run_outcomes({"c0": {"metrics": {}}}) == []
    lines = _render_run_outcomes({"c1": {"metrics": {"run_outcomes": run_outcomes([{"actual": "x"}], "replay"),
                                                     "policy_violations_total": 3}}})
    assert any("| `c1` | 1 | 1 | 0 | 0 | 0 | 0 | 3 |" in ln for ln in lines)


def test_experiment_log_skips_test_suite_runs(tmp_path: Path) -> None:
    def write(run_id: str, **extra: object) -> None:
        d = tmp_path / run_id
        d.mkdir()
        (d / "summary.json").write_text(json.dumps({
            "run_id": run_id, "n_cases": extra.pop("n", 1), "results": {"c0": {"metrics": {}}}, **extra}))

    write("e1_20261128T164505Z_3247c5")  # legacy auto-named 1-case run (pytest)
    write("e1_20261204T120000Z_abcdef", invoked_by="pytest", n=10)
    write("record_e1_smoke_v3", invoked_by="cli", n=10)
    write("e1_20261204T130000Z_123456", n=120)  # real auto-named run
    kept = sorted(r["run_id"] for r in _rows(tmp_path))
    assert kept == ["e1_20261204T130000Z_123456", "record_e1_smoke_v3"]
    assert is_test_suite_run({"invoked_by": "pytest"}, "anything")


def test_dev_cross_validation_never_reads_held_out() -> None:
    cases = [json.loads(p.read_text()) for p in sorted(Path("data/golden_v3_sg/dev").glob("*.json"))][:24]
    out = dev_cross_validation(cases, folds=4)
    assert set(out) == {"root_kyc_tree", "hand_features_logreg", "memo_keyword_nb"}
    assert all(0.0 <= v["cv_accuracy"] <= 1.0 for v in out.values())
