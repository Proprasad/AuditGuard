"""Audit area 8: RAGAS faithfulness and answer relevancy through the judge cassette (offline, scripted judge)."""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("ragas")

from eval import ragas_llm  # noqa: E402
from ragas.embeddings.base import BaseRagasEmbedding  # noqa: E402
from src.llm.replay import CassetteMissError  # noqa: E402
from tests.fakes import make_text_turn  # noqa: E402


class _Emb(BaseRagasEmbedding):
    def embed_text(self, text: str, **_: Any) -> list[float]:
        return [1.0, float(len(text) % 3)]

    async def aembed_text(self, text: str, **_: Any) -> list[float]:
        return self.embed_text(text)


class _Judge:
    """Supports a claim only if the passage text it names is in the prompt; `broken` truncates NLI output."""

    def __init__(self, broken: bool = False) -> None:
        self.calls, self.broken = 0, broken

    async def chat(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        self.calls += 1
        name = kwargs["response_format"]["json_schema"]["name"]
        prompt = messages[0]["content"]
        if "Statement" in name and "NLI" not in name:
            return make_text_turn(json.dumps({"statements": ["the flag is RED-1"]}))
        if "NLI" in name:
            if self.broken:
                return make_text_turn('{"statements": [')
            verdict = int("flag=RED-1" in prompt)
            return make_text_turn(json.dumps({"statements": [
                {"statement": "the flag is RED-1", "reason": "r", "verdict": verdict}]}))
        return make_text_turn(json.dumps({"question": "what flag?", "noncommittal": 0}))


SAMPLES = [
    {"mode": "c1_single", "alert_id": "A", "question": "q", "answer": "the flag is RED-1", "contexts": ["flag=RED-1"]},
    {"mode": "c1_single", "alert_id": "B", "question": "q", "answer": "the flag is RED-1", "contexts": ["flag=BLUE"]},
]


async def test_faithfulness_uses_own_contexts_and_control_uses_another_case() -> None:
    out = await ragas_llm.evaluate(SAMPLES, ragas_llm.JudgeLLM(_Judge()), _Emb())
    by_alert = {r["alert_id"]: r for r in out["rows"]}
    assert (by_alert["A"]["faithfulness"], by_alert["A"]["control"]) == (1.0, 0.0)
    assert (by_alert["B"]["faithfulness"], by_alert["B"]["control"]) == (0.0, 1.0)
    assert out["n_judge_errors"] == 0 and 0.0 < out["summary"]["c1_single"]["answer_relevancy"] <= 1.0


async def test_malformed_judge_output_is_an_error_not_a_score() -> None:
    out = await ragas_llm.evaluate(SAMPLES, ragas_llm.JudgeLLM(_Judge(broken=True)), _Emb())
    assert out["n_judge_errors"] == 4, "faithfulness and control for both samples"
    assert out["summary"]["c1_single"]["faithfulness"] is None


async def test_recorder_is_used_only_on_a_cassette_miss() -> None:
    class _Empty:
        async def chat(self, *_: Any, **__: Any) -> Any:
            raise CassetteMissError("miss")

    recorder = _Judge()
    llm = ragas_llm.JudgeLLM(_Empty(), recorder)
    await ragas_llm.evaluate(SAMPLES[:1], llm, _Emb())
    assert recorder.calls > 0
    with pytest.raises(CassetteMissError):
        await ragas_llm.evaluate(SAMPLES[:1], ragas_llm.JudgeLLM(_Empty()), _Emb())


def test_samples_come_from_the_dev_smoke_cassette() -> None:
    samples = ragas_llm.load_samples()
    assert {s["mode"] for s in samples} == {"c1_single", "c2_multi"}
    assert all(s["alert_id"].startswith("ALT-SG3-D") and s["contexts"] and s["answer"] for s in samples)
