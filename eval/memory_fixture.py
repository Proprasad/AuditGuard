"""
Dev-only long-term memory fixture (audit area 9).

Evaluation runs never commit a human approval, so long-term memory is always empty and the "memory on" and
"memory off" arms of E3 cannot differ. This fixture gives about half of the dev customers one or two earlier case
episodes, so the arms can be compared on dev. It is SYNTHETIC: no person approved these episodes, and any result that
uses it must say so.

* Dev cases only. Any other split, or a case marked held-out, raises `PermissionError`.
* No label leakage: whether a customer has history, and each earlier disposition, come from a hash of the customer ID,
  never from the case's labels.
* Deterministic, with fixed dates, so prompts (and cassettes) are reproducible.

Enabled by `memory_fixture: dev` in an experiment YAML (`config/experiments/E3_dev_memory.yaml`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any

import typer

from src.memory.backend import subject_ns
from src.memory.store import LongTermMemoryStore

DISPOSITIONS = ("escalate_str", "close_benign", "request_info")
DATES = ("2025-06-10T09:00:00+00:00", "2025-11-21T09:00:00+00:00")  # before every golden_v3_sg alert


def fixture_episodes(customer_id: str) -> list[dict[str, Any]]:
    """The earlier episodes of one customer (none for about half of them)."""
    digest = hashlib.sha256(f"memory-fixture:{customer_id}".encode()).digest()
    if digest[0] % 2:
        return []
    return [
        {"alert_id": f"ALT-FIXTURE-{digest[1:4].hex().upper()}-{i}", "disposition": DISPOSITIONS[digest[4 + i] % 3],
         "archived_at": DATES[i], "source": "synthetic dev fixture (not a human approval)"}
        for i in range(1 + digest[4] % 2)
    ]


def _root_customer(case: dict[str, Any]) -> str:
    profiles = case.get("kyc_profiles") or {}
    rows = profiles.values() if isinstance(profiles, dict) else profiles
    root = next((p for p in rows if p.get("account_id") == case["root_account"]), {})
    return str(root.get("customer_id") or f"CUST-{case['root_account']}")


def seed_dev_memory(store: LongTermMemoryStore, cases: Sequence[dict[str, Any]], split: str) -> int:
    """Write the fixture for the root customers of `cases`; returns how many customers now have history."""
    not_dev = any(c.get("is_held_out") or c.get("split") not in (None, "dev") for c in cases)
    if split not in ("dev", "v3_dev") or not_dev:
        raise PermissionError(f"the memory fixture is for dev cases only (split={split!r})")
    seeded = 0
    for customer in sorted({_root_customer(c) for c in cases}):
        episodes = fixture_episodes(customer)
        for i, episode in enumerate(episodes):
            store.backend.put(subject_ns(customer), f"fixture-{i}", episode)
        seeded += bool(episodes)
    return seeded


def maybe_seed_dev_memory(
    store: LongTermMemoryStore, cases: Sequence[dict[str, Any]], split: str, exp_config: dict[str, Any]
) -> None:
    """Seed the fixture when the experiment YAML asks for it (`memory_fixture`)."""
    if exp_config.get("memory_fixture"):
        typer.echo(f"Synthetic dev memory fixture: {seed_dev_memory(store, cases, split)} customers with history")
