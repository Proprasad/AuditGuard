"""The clean `fresh_holdout` split: generated after the 2026-11-30 tuning, isolated like every evaluation split."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from data.generator_v2.labels import structural_fingerprint
from eval.build_fresh_holdout_v2 import EXISTING_DIRS, FRESH_DIR
from eval.run_eval import load_cases
from src.db.seeder import _assert_not_eval_case
from src.reflexion.loop import sanitize_trace_for_reflector

REPO_ROOT = Path(__file__).resolve().parents[1]


def _cases(directory: Path) -> list[dict[str, object]]:
    return [json.loads(fp.read_text(encoding="utf-8")) for fp in sorted((REPO_ROOT / directory).glob("*.json"))]


def test_fresh_split_loads_and_is_marked_held_out() -> None:
    cases = load_cases("fresh_holdout")
    assert len(cases) == 120
    assert {c["split"] for c in cases} == {"fresh_holdout"}
    assert all(c["is_held_out"] is True for c in cases)


def test_fresh_split_is_disjoint_from_every_tuned_case() -> None:
    fresh = _cases(FRESH_DIR)
    existing = [c for d in EXISTING_DIRS for c in _cases(d)]
    assert not {c["case_id"] for c in fresh} & {c["case_id"] for c in existing}
    assert not {c["alert_id"] for c in fresh} & {c["alert_id"] for c in existing}
    assert not {structural_fingerprint(c) for c in fresh} & {structural_fingerprint(c) for c in existing}


def test_fresh_split_never_reaches_runtime_db_or_reflexion() -> None:
    case = load_cases("fresh_holdout")[0]
    with pytest.raises(PermissionError):
        _assert_not_eval_case({**case, "is_held_out": False})
    with pytest.raises(PermissionError):
        sanitize_trace_for_reflector({**case, "is_held_out": False}, actual_disposition="request_info")


def test_runtime_code_never_reads_fresh_split_directory() -> None:
    pattern = re.compile(r"fresh_holdout/")
    offenders = [
        fp.relative_to(REPO_ROOT).as_posix()
        for root in ("src", "data")
        for fp in (REPO_ROOT / root).rglob("*.py")
        if pattern.search(fp.read_text(encoding="utf-8"))
    ]
    assert offenders == []
