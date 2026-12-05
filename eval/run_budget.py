"""
Spending cap for one evaluation run (`budgets.max_cost_usd_per_run` in config/models.yaml; `--max-run-cost-usd`).

A case may start only while the money already spent plus the worst case of every case in flight (each bounded by
`budgets.max_cost_usd_per_case`) stays within the cap, so a run cannot overshoot it. Once the cap is reached no new case
starts, cases already in flight finish and are saved, and the run stops with `RunBudgetExceeded`, the same way it does
when the provider refuses a call: scored cases are kept and `--run-id <id> --resume` continues later. Cases reused by
`--resume` cost nothing in this run. Offline and replay runs spend nothing, so the cap never stops them.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from src.llm.client import LLMClientError


class RunBudgetExceeded(LLMClientError):
    """The run's spending cap was reached; the remaining cases were not started."""


class RunCostGuard:
    def __init__(self, cap_usd: Decimal, per_case_max_usd: Decimal) -> None:
        self.cap = cap_usd
        self.per_case = per_case_max_usd
        self.spent = Decimal("0")
        self.in_flight = 0
        self.skipped = 0

    def try_start(self) -> bool:
        """Reserve the worst-case cost of one more case; False (and nothing reserved) when it would pass the cap."""
        if self.spent + (self.in_flight + 1) * self.per_case > self.cap:
            self.skipped += 1
            return False
        self.in_flight += 1
        return True

    def finish(self, cost_usd: Any) -> None:
        """Release the reservation and book the case's real cost (the worst case when it is unknown)."""
        self.in_flight -= 1
        try:
            self.spent += Decimal(str(cost_usd)) if cost_usd is not None else self.per_case
        except ArithmeticError:
            self.spent += self.per_case

    def raise_if_skipped(self) -> None:
        if self.skipped:
            raise RunBudgetExceeded(
                f"run spending cap of ${self.cap} reached after ${self.spent.quantize(Decimal('0.0001'))}; "
                f"{self.skipped} case(s) not started"
            )
