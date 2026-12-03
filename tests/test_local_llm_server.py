"""
`OPENAI_CHAT_TEMPLATE_KWARGS` for OpenAI-compatible local servers (Qwen on oMLX needs `enable_thinking: false`, or
JSON mode returns garbage). It must reach the wire request and must never change cassette keys.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.agent import llm_client
from src.llm.client import _wire_payload
from src.llm.replay import canonical_request_envelope, compute_cassette_key

_MSGS = [{"role": "user", "content": "hi"}]


def _wire() -> dict[str, object]:
    return _wire_payload(
        model="Qwen3.5-9B-OptiQ-4bit",
        messages=_MSGS,
        tools=None,
        temperature=Decimal("0.1"),
        max_tokens=64,
        response_format={"type": "json_object"},
        seed=None,
    )


def _key() -> str:
    return compute_cassette_key(
        canonical_request_envelope(model="Qwen3.5-9B-OptiQ-4bit", messages=_MSGS, temperature=Decimal("0.1"))
    )


@pytest.fixture(autouse=True)
def _no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_client, "_cached_dotenv", lambda: {})


def test_unset_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_CHAT_TEMPLATE_KWARGS", raising=False)
    assert "chat_template_kwargs" not in _wire()


def test_set_reaches_wire_but_not_cassette_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_CHAT_TEMPLATE_KWARGS", raising=False)
    key_without = _key()
    monkeypatch.setenv("OPENAI_CHAT_TEMPLATE_KWARGS", '{"enable_thinking": false}')
    assert _wire()["chat_template_kwargs"] == {"enable_thinking": False}
    assert _key() == key_without


@pytest.mark.parametrize("bad", ["not json", "[1, 2]"])
def test_malformed_value_fails_loudly(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("OPENAI_CHAT_TEMPLATE_KWARGS", bad)
    with pytest.raises(ValueError, match="OPENAI_CHAT_TEMPLATE_KWARGS"):
        _wire()


def test_integer_literals_sent_as_strings_are_coerced_for_integer_params() -> None:
    from src.agent.tool_schemas import coerce_llm_arguments

    out = coerce_llm_arguments(
        "find_candidate_fund_flows",
        {"root_account": "123", "time_window_days": "30", "max_hops": " 4 ", "amount_tolerance": "0.10"},
    )
    assert out["time_window_days"] == 30 and out["max_hops"] == 4
    assert out["root_account"] == "123"  # declared string: untouched
    assert out["amount_tolerance"] == "0.10"  # not an integer param: untouched


@pytest.mark.parametrize("bad", ["30.5", "thirty", "1e3", ""])
def test_non_integer_strings_are_left_for_strict_validation(bad: str) -> None:
    from src.agent.tool_schemas import coerce_llm_arguments
    from src.config import get_policy

    out = coerce_llm_arguments("find_candidate_fund_flows", {"root_account": "A", "time_window_days": bad})
    assert out["time_window_days"] == bad
    errors = get_policy().validate_graph_params(out)
    assert errors and "must be an integer" in errors[0]


def test_bounds_error_distinguishes_type_from_range() -> None:
    from src.config import get_policy

    policy = get_policy()
    assert "outside allowed" in policy.validate_graph_params({"time_window_days": 10_000})[0]
    assert "must be an integer" in policy.validate_graph_params({"time_window_days": "30"})[0]
    assert policy.validate_graph_params({"time_window_days": 30}) == []


def test_refused_calls_count_as_attempts_so_error_rate_stays_a_proportion() -> None:
    from eval.run_eval import _rejected_before_execution

    errors = [
        {"server": "agent-tools", "tool": "find_candidate_fund_flows", "error_code": "POLICY_BOUNDS_EXCEEDED"},
        {"server": "agent-tools", "tool": "calc", "error_code": "CALC_INPUT_ERROR"},  # charged: already a call
        {"server": "graph-engine", "tool": "find_candidate_fund_flows", "error_code": "TOOL_ERROR"},  # executed
    ]
    assert _rejected_before_execution(errors) == 1
