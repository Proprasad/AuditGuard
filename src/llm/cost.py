"""
Deterministic Decimal token-cost accounting.

Prices live in exactly one place, `pricing:` in `config/models.yaml` (audit AG2-11); unlisted slugs use
`pricing.default`. Cost accounting is always exact, deterministic, and never floating-point.
"""

from __future__ import annotations

from decimal import Decimal

from src.config import get_policy


def get_model_rates_per_million(model: str) -> tuple[Decimal, Decimal]:
    """Return `(input_per_million_usd, output_per_million_usd)` for `model` from the policy price table."""
    policy = get_policy()
    price = policy.pricing.get(model) or policy.pricing["default"]
    return price.input_per_million_usd, price.output_per_million_usd


def compute_call_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    """Exact USD cost (`Decimal` quantised to 1e-6) for one LLM call."""
    return get_policy().estimate_cost_usd(model, max(0, prompt_tokens), max(0, completion_tokens))


def estimate_prompt_ceiling_usd(model: str, messages: list[dict[str, object]], max_tokens: int) -> Decimal:
    """Conservative upper-bound cost of a call before it is sent (prompt ~ chars/4, completion = `max_tokens`)."""
    approx_chars = sum(len(str(m.get("content", ""))) for m in messages)
    approx_prompt_tokens = max(1, approx_chars // 4)
    return compute_call_cost_usd(model, approx_prompt_tokens, max(64, max_tokens))
