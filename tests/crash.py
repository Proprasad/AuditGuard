"""Test-only crash injection for checkpoint/resume tests (kept out of the production entry point, audit AG2-23)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class SimulatedCrashInterrupt(RuntimeError):
    """Raised intentionally after a node's checkpoint is committed, to simulate a process crash."""


def crash_after(node: str) -> Callable[[dict[str, Any]], None]:
    """`on_node` observer for `run_graph` (and the mode wrappers) that raises once `node` has been checkpointed."""

    def observer(inv: dict[str, Any]) -> None:
        if inv.get("current_node") == node:
            raise SimulatedCrashInterrupt(f"Simulated crash after {node}")

    return observer
