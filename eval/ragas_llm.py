"""
RAGAS LLM-judged metrics on the E1 smoke worksheets (audit area 8): faithfulness and answer relevancy.

* Samples come from an agent smoke cassette: for each C1/C2 dev case, the last complete `finish` the model submitted
  (its rationale is the answer) and every tool output that run saw (the retrieved contexts). No held-out case is read.
* The judge is the policy judge model (a different family from the agents), called through `LLMClient` at temperature
  0, so calls record into `eval/cassettes/ragas_smoke.jsonl` and replay offline. Recording resumes: calls already in
  the cassette are not sent again.
* Negative control: each answer is also scored against another case's contexts. If that score is not clearly lower, the
  judge is not measuring faithfulness.
* Not calibrated: the result carries the human-calibration status and must not be quoted as a quality claim until the
  annotators' labels exist (docs/CONTRIBUTIONS.md, "Pending human sign-offs").

    python -m eval.ragas_llm --mode record --output runs/rag_review/wave2_audit/ragas_llm.json
    python -m eval.ragas_llm --mode replay

Needs `[eval]` (ragas) and, for answer relevancy, `[rag]` (a local sentence-transformers model).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
from pathlib import Path
from typing import Any, Optional

from ragas.embeddings.base import BaseRagasEmbedding
from ragas.llms.base import InstructorBaseRagasLLM
from ragas.metrics.collections import AnswerRelevancy, Faithfulness

from eval.judge import validate_cross_family_judge
from src.config import get_policy
from src.guardrails.hooks import decode_llm_tool_content
from src.llm.client import LLMClient, LLMClientProtocol
from src.llm.replay import CassetteMissError

SMOKE_CASSETTE = Path("eval/cassettes/e1_smoke_v3_10.jsonl")
JUDGE_CASSETTE = Path("eval/cassettes/ragas_smoke.jsonl")
CALIBRATION = Path("eval/replay_bundle/calibration_status.json")
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MAX_TOKENS = 4096  # NLI output lists one verdict and reason per statement
_ALERT = re.compile(r"ALT-[A-Z0-9]+-[A-Z0-9]+")


def _tool_contexts(messages: list[dict[str, Any]]) -> list[str]:
    out = []
    for m in messages:
        if m.get("role") != "tool" or m.get("name") in (None, "finish"):
            continue
        try:
            data = decode_llm_tool_content(str(m["content"]))
        except (ValueError, KeyError):
            continue
        if isinstance(data, dict) and (data.get("error_code") or data.get("error")):
            continue
        out.append(f"{m['name']}: {json.dumps(data, ensure_ascii=False, sort_keys=True)}")
    return out


def load_samples(cassette: Path = SMOKE_CASSETTE) -> list[dict[str, Any]]:
    """One sample per (mode, alert): question, rationale, and the tool outputs the run retrieved."""
    contexts: dict[tuple[str, str], dict[str, None]] = {}
    answers: dict[tuple[str, str], str] = {}
    for line in cassette.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        messages = entry["request"]["messages"]
        agent = "c2_multi" if "AGENT=c2" in str(messages[0].get("content", ""))[:120] else "c1_single"
        found = _ALERT.search(json.dumps(messages))
        if not found:
            continue
        key = (agent, found.group(0))
        contexts.setdefault(key, {}).update(dict.fromkeys(_tool_contexts(messages)))
        for call in entry["response"].get("tool_calls") or []:
            rationale = str((call.get("arguments") or {}).get("recommendation_rationale") or "").strip()
            if call.get("name") == "finish" and rationale:
                answers[key] = rationale
    return [
        {"mode": mode, "alert_id": alert, "answer": answers[(mode, alert)],
         "question": f"What disposition does the evidence support for alert {alert}, and why?",
         "contexts": list(contexts[(mode, alert)])}
        for mode, alert in sorted(answers) if contexts[(mode, alert)]
    ]


class JudgeLLM(InstructorBaseRagasLLM):
    """RAGAS structured-output calls through our cassette clients; a recorder is used only on a cassette miss."""

    def __init__(self, replay: LLMClientProtocol, recorder: Optional[LLMClientProtocol] = None) -> None:
        self._replay, self._recorder = replay, recorder
        self._memo: dict[tuple[str, str], Any] = {}
        self.model = get_policy().model_for("judge").model_id

    def generate(self, prompt: str, response_model: type[Any]) -> Any:
        return asyncio.run(self.agenerate(prompt, response_model))

    async def agenerate(self, prompt: str, response_model: type[Any]) -> Any:
        key = (prompt, response_model.__name__)
        if key not in self._memo:
            schema = {"name": response_model.__name__, "strict": True, "schema": response_model.model_json_schema()}
            kwargs: dict[str, Any] = {"model": self.model, "temperature": "0.0", "max_tokens": MAX_TOKENS,
                                      "response_format": {"type": "json_schema", "json_schema": schema}}
            messages = [{"role": "user", "content": prompt}]
            try:
                resp = await self._replay.chat(messages, **kwargs)
            except CassetteMissError:
                if self._recorder is None:
                    raise
                resp = await self._recorder.chat(messages, **kwargs)
            self._memo[key] = response_model.model_validate_json(resp.text)
        return self._memo[key]


class LocalEmbedding(BaseRagasEmbedding):
    def __init__(self, model: str = EMBED_MODEL) -> None:
        super().__init__()
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(model, device="cpu")

    def embed_text(self, text: str, **_: Any) -> list[float]:
        return [float(x) for x in self._model.encode([text], normalize_embeddings=True)[0]]

    async def aembed_text(self, text: str, **_: Any) -> list[float]:
        return self.embed_text(text)


def _mean(values: list[float]) -> Optional[float]:
    ok = [v for v in values if not math.isnan(v)]
    return round(sum(ok) / len(ok), 4) if ok else None


async def _score(sample: dict[str, Any], other: dict[str, Any], llm: JudgeLLM, emb: BaseRagasEmbedding
                 ) -> dict[str, Any]:
    """Scores for one sample; a judge reply that does not parse is reported as an error, never as a score."""
    faith, relevancy = Faithfulness(llm=llm), AnswerRelevancy(llm=llm, embeddings=emb, strictness=1)
    q, a = sample["question"], sample["answer"]
    row: dict[str, Any] = {"mode": sample["mode"], "alert_id": sample["alert_id"],
                           "context_chars": sum(map(len, sample["contexts"]))}
    for name, call in (
        ("faithfulness", lambda: faith.ascore(user_input=q, response=a, retrieved_contexts=sample["contexts"])),
        ("control", lambda: faith.ascore(user_input=q, response=a, retrieved_contexts=other["contexts"])),
        ("answer_relevancy", lambda: relevancy.ascore(user_input=q, response=a)),
    ):
        try:
            row[name] = float((await call()).value)
        except ValueError as exc:  # pydantic.ValidationError: truncated or malformed judge output
            row[name], row[f"{name}_error"] = math.nan, str(exc)[:200]
    return row


async def evaluate(samples: list[dict[str, Any]], llm: JudgeLLM, emb: BaseRagasEmbedding) -> dict[str, Any]:
    rows = []
    for i, s in enumerate(samples):  # sequential: one request at a time on the local server
        same_mode = [x for x in samples if x["mode"] == s["mode"] and x["alert_id"] != s["alert_id"]]
        other = same_mode[i % len(same_mode)] if same_mode else s
        rows.append(await _score(s, other, llm, emb))
    metrics = ("faithfulness", "control", "answer_relevancy")
    summary = {m: {k: _mean([r[k] for r in rows if r["mode"] == m]) for k in metrics}
               | {"n": sum(r["mode"] == m for r in rows)} for m in sorted({r["mode"] for r in rows})}
    status = json.loads(CALIBRATION.read_text(encoding="utf-8"))["status"] if CALIBRATION.exists() else "unknown"
    return {
        "judge_model": llm.model, "human_calibration": status, "summary": summary,
        "n_judge_errors": sum(f"{k}_error" in r for r in rows for k in metrics),
        "control_note": "`control` scores each answer against another case's contexts; it should be far lower.",
        "rows": rows,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=("record", "replay"), default="replay")
    ap.add_argument("--cassette", type=Path, default=JUDGE_CASSETTE)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    validate_cross_family_judge()
    a.cassette.touch()
    client: dict[str, Any] = {"cassette_path": a.cassette, "run_id": "ragas_llm"}
    recorder = LLMClient(mode="record", **client) if a.mode == "record" else None
    samples = load_samples()[: a.limit or None]
    res = asyncio.run(evaluate(samples, JudgeLLM(LLMClient(mode="replay", **client), recorder), LocalEmbedding()))
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
