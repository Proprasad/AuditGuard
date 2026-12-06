"""Resumable experiment runs (`eval/resume.py`, `eval/run_eval.py --resume`)."""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import uuid4

import pytest
import typer

import eval.run_eval as run_eval_mod
from eval.resume import (
    ResumeMismatchError,
    case_file,
    load_completed_case,
    prepare_run_manifest,
    write_json_atomic,
)
from eval.run_eval import run as run_eval_cmd
from src.llm.client import LLMClientError


@pytest.fixture
def run_id() -> Iterator[str]:
    rid = f"test_resume_{uuid4().hex[:8]}"
    yield rid
    shutil.rmtree(Path("runs") / rid, ignore_errors=True)


def _record(case_id: str = "CASE-1", mode: str = "c1_single", seed: Any = 42) -> dict[str, Any]:
    return {"case_id": case_id, "mode": mode, "seed": seed, "disposition": "request_info", "correct": False}


def test_load_completed_case_matches_case_mode_and_seed(tmp_path: Path) -> None:
    path = case_file(tmp_path, "c1_single", 0, "CASE-1")
    assert load_completed_case(path, "CASE-1", "c1_single", 42) is None  # missing
    write_json_atomic(path, _record())
    assert load_completed_case(path, "CASE-1", "c1_single", 42) == _record()
    assert load_completed_case(path, "CASE-1", "c1_single", 43) is None  # other repeat seed
    assert load_completed_case(path, "CASE-1", "c2_multi", 42) is None
    assert load_completed_case(path, "CASE-2", "c1_single", 42) is None
    path.write_text('{"case_id": "CASE-1", "mode": "c1_', encoding="utf-8")  # truncated write
    assert load_completed_case(path, "CASE-1", "c1_single", 42) is None
    write_json_atomic(path, {"case_id": "CASE-1", "mode": "c1_single", "seed": 42})  # not scored
    assert load_completed_case(path, "CASE-1", "c1_single", 42) is None
    assert not list(tmp_path.glob(".*.tmp"))


def test_resume_refuses_different_settings(tmp_path: Path) -> None:
    manifest = {"experiment_id": "E1", "split": "held_out", "repeats": 3, "llm_mode": "live", "seed": 42}
    prepare_run_manifest(tmp_path, manifest, resume=False)
    prepare_run_manifest(tmp_path, dict(manifest), resume=True)
    with pytest.raises(ResumeMismatchError, match="repeats"):
        prepare_run_manifest(tmp_path, {**manifest, "repeats": 1}, resume=True)


def _run(rid: str, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"config": "E1", "split": "v2_dev", "repeats": 1, "limit": 2, "llm": "offline"}
    return run_eval_cmd(**{**args, "run_id": rid, **kw})


def test_resume_reuses_scored_cases_without_rerunning(run_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    first = _run(run_id)

    async def _must_not_run(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise AssertionError("resume re-ran a case that was already scored")

    monkeypatch.setattr(run_eval_mod, "run_case", _must_not_run)
    second = _run(run_id, resume=True)
    for mode, entry in first["results"].items():
        assert second["results"][mode]["metrics"]["disposition_accuracy"] == entry["metrics"]["disposition_accuracy"]
        assert second["results"][mode]["cases"] == entry["cases"]
    status = json.loads((Path("runs") / run_id / "run_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "complete"
    with pytest.raises(typer.BadParameter, match="settings differ"):
        _run(run_id, resume=True, repeats=2)


def test_provider_refusal_keeps_cases_and_resume_finishes(run_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    real_run_case = run_eval_mod.run_case

    async def _refuse_llm_modes(case: dict[str, Any], mode: str, **kw: Any) -> dict[str, Any]:
        if mode == "c1_single":
            raise LLMClientError("LLM HTTP 403: Key limit exceeded. Manage it at https://example.invalid/keys/abc")
        return await real_run_case(case, mode, **kw)

    monkeypatch.setattr(run_eval_mod, "run_case", _refuse_llm_modes)
    with pytest.raises(typer.Exit) as exit_info:
        _run(run_id)
    assert exit_info.value.exit_code == 2
    run_dir = Path("runs") / run_id
    status = json.loads((run_dir / "run_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "aborted"
    assert status["completed_specs"] == ["c0_fixed", "rule_engine"]
    assert "Key limit exceeded" in status["reason"] and "https://" not in status["reason"]
    assert not (run_dir / "summary.json").exists()
    kept = sorted(p.name.split("__")[0] for p in (run_dir / "cases").glob("*.json"))
    assert kept == ["c0_fixed", "c0_fixed", "rule_engine", "rule_engine"]

    calls: list[str] = []

    async def _count(case: dict[str, Any], mode: str, **kw: Any) -> dict[str, Any]:
        calls.append(mode)
        return await real_run_case(case, mode, **kw)

    monkeypatch.setattr(run_eval_mod, "run_case", _count)
    summary = _run(run_id, resume=True)
    assert sorted(calls) == ["c1_single", "c1_single", "c2_multi", "c2_multi"]
    assert set(summary["results"]) == {"c0_fixed", "rule_engine", "c1_single", "c2_multi"}
    assert json.loads((run_dir / "run_status.json").read_text(encoding="utf-8"))["status"] == "complete"


def test_manifest_records_the_configuration_fingerprint_and_resume_checks_it(tmp_path: Path) -> None:
    """Held-out results must be traceable to a frozen configuration (prompt versions, config and corpus hashes)."""
    from eval.fingerprint import config_fingerprint
    from eval.resume import MANIFEST_KEYS, ResumeMismatchError, build_manifest, prepare_run_manifest

    m = build_manifest({"experiment_id": "E1", "modes": ["c1_single"]}, split="held_out", repeats=1, llm_mode="live",
                       seed=42, limit=0)
    fp = m["fingerprint"]
    assert fp == config_fingerprint() and "fingerprint" in MANIFEST_KEYS
    assert fp["prompt_versions"]["c1_investigator"] and len(fp["models_yaml_sha256"]) == 64
    assert len(fp["corpus_sha256"]) == 64 and len(m["provenance"]["git_commit"]) >= 7
    prepare_run_manifest(tmp_path, m, resume=False)
    changed = {**m, "fingerprint": {**fp, "models_yaml_sha256": "0" * 64}}
    with pytest.raises(ResumeMismatchError, match="fingerprint"):
        prepare_run_manifest(tmp_path, changed, resume=True)
    prepare_run_manifest(tmp_path, {**m, "provenance": {"git_commit": "other", "git_tracked_changes": True}},
                         resume=True)  # a new commit alone (e.g. documentation) does not block a resume
