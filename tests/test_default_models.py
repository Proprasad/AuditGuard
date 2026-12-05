"""The replay gates use the recorded models even when `.env` selects hosted ones."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.config import get_policy, reload_policy, use_default_models


def test_use_default_models_ignores_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    default = get_policy().model_for("c1_investigator").model_id
    judge = get_policy().model_for("judge").model_id
    monkeypatch.setenv("OPENAI_MODEL", "openai/gpt-5-mini")
    monkeypatch.setenv("JUDGE_MODEL", "google/gemini-3.1-flash-lite")
    try:
        assert reload_policy().model_for("c1_investigator").model_id == "openai/gpt-5-mini"
        use_default_models()
        assert get_policy().model_for("c1_investigator").model_id == default
        assert get_policy().model_for("judge").model_id == judge
    finally:
        monkeypatch.undo()
        reload_policy()


def test_reasoning_effort_follows_role_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.llm.client import _wire_payload, reasoning_effort_for

    monkeypatch.delenv("OPENAI_REASONING_EFFORT", raising=False)
    spec = get_policy().model_for("c2_specialists")
    assert reasoning_effort_for(spec.model_id, "c2_specialist") == (spec.reasoning_effort or "low")
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "medium")
    assert reasoning_effort_for(spec.model_id, "c2_specialist") == "medium"
    payload = _wire_payload(model="openai/gpt-5-mini", messages=[], tools=None, temperature=None, max_tokens=8,
                            response_format=None, seed=None, reasoning_effort="high")
    assert "reasoning" not in payload  # no temperature given: nothing to replace
    payload = _wire_payload(model="openai/gpt-5-mini", messages=[], tools=None, temperature=Decimal("0.1"),
                            max_tokens=8, response_format=None, seed=None, reasoning_effort="high")
    assert payload["reasoning"] == {"effort": "high"} and "temperature" not in payload
