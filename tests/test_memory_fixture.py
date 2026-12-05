"""Audit area 9: the dev memory fixture is synthetic, label-independent, dev-only, and reaches agents via the store."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eval.memory_fixture import fixture_episodes, seed_dev_memory
from eval.run_eval import prepare_isolated_eval_db
from src.db.database import get_db
from src.db.seeder import upsert_case_into_db
from src.memory.store import memory_store
from src.memory.subject_history import subject_history
from src.models import Alert, RiskLevel

CASES = [json.loads(p.read_text()) for p in sorted(Path("data/golden_v3_sg/dev").glob("CASE-*.json"))]


def test_fixture_is_deterministic_and_independent_of_labels() -> None:
    episodes = {c["root_account"]: fixture_episodes(f"CUST-{c['root_account']}") for c in CASES}
    assert episodes == {c["root_account"]: fixture_episodes(f"CUST-{c['root_account']}") for c in CASES}
    share = sum(bool(v) for v in episodes.values()) / len(episodes)
    assert 0.3 < share < 0.7
    # Same customer, different label: same history (labels are not an input).
    relabelled = [{**c, "gold_disposition": "close_benign"} for c in CASES]
    assert [fixture_episodes(f"CUST-{c['root_account']}") for c in relabelled] == list(episodes.values())


def test_fixture_refuses_every_split_but_dev() -> None:
    with pytest.raises(PermissionError):
        seed_dev_memory(memory_store, CASES[:1], "held_out")
    with pytest.raises(PermissionError):
        seed_dev_memory(memory_store, [{**CASES[0], "is_held_out": True}], "dev")


def test_seeded_history_reaches_the_alerts_customer(isolated_operational_db: Any) -> None:
    prepare_isolated_eval_db()
    assert seed_dev_memory(memory_store, CASES, "dev") > 0
    case = next(c for c in CASES if fixture_episodes(f"CUST-{c['root_account']}"))
    with get_db() as conn:
        upsert_case_into_db(conn, {"case_id": case["case_id"], **case})
    alert = Alert(alert_id=case["alert_id"], rule_name="X", root_account=case["root_account"],
                  total_amount_inr=case["total_amount_inr"], risk_level=RiskLevel.HIGH)
    history = subject_history(alert, memory_enabled=True)
    assert history is not None and history["prior_dispositions"]
    assert subject_history(alert, memory_enabled=False) is None
