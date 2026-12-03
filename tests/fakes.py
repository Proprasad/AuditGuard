"""
Scripted offline `FakeLLM` implementing `LLMClientProtocol` for deterministic unit tests
of C1/C2 tool-calling loops, RBAC, bounds, budgets, repair retries, and forced finishes.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
import json
from pathlib import Path
import threading
from typing import Any, Optional, Union

from src.llm.replay import CassetteStore, canonical_request_envelope, compute_cassette_key
from src.llm.schemas import ChatResponse, TokenUsage, ToolCallRequest

StepHandler = Callable[[list[dict[str, Any]], Optional[list[dict[str, Any]]]], ChatResponse]
ScriptItem = Union[ChatResponse, StepHandler]


def make_tool_turn(
    *calls: tuple[str, dict[str, Any]],
    text: str = "",
    prompt_tokens: int = 120,
    completion_tokens: int = 60,
    cost_usd: str | Decimal = "0.000150",
    model: str = "fake/gpt-5-mini",
) -> ChatResponse:
    """Construct a scripted assistant turn containing one or more OpenAI function tool calls."""
    tcs = [
        ToolCallRequest(
            id=f"call_{idx + 1}",
            name=name,
            arguments=args,
            raw_arguments=json.dumps(args, sort_keys=True),
        )
        for idx, (name, args) in enumerate(calls)
    ]
    return ChatResponse(
        text=text,
        tool_calls=tcs,
        usage=TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
        model=model,
        cost_usd=Decimal(str(cost_usd)),
        latency_s=0.005,
        finish_reason="tool_calls",
    )


def make_text_turn(
    text: str,
    *,
    prompt_tokens: int = 100,
    completion_tokens: int = 40,
    cost_usd: str | Decimal = "0.000110",
    model: str = "fake/gpt-5-mini",
) -> ChatResponse:
    """Construct a scripted plain-text / JSON assistant turn with zero tool calls."""
    return ChatResponse(
        text=text,
        tool_calls=[],
        usage=TokenUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
        model=model,
        cost_usd=Decimal(str(cost_usd)),
        latency_s=0.004,
        finish_reason="stop",
    )


class FakeLLM:
    """
    Thread/task-safe scripted fake LLM.

    Supports either a flat `script` sequence or `role_scripts` keyed by role substring
    found in the leading system message (ideal for concurrent `asyncio.gather` C2 tests).
    """

    def __init__(
        self,
        script: Optional[Sequence[ScriptItem]] = None,
        *,
        role_scripts: Optional[dict[str, Sequence[ScriptItem]]] = None,
        runs_dir: Optional[Path] = None,
        run_id: str = "fake_run",
    ) -> None:
        self._script = list(script or [])
        self._cursor = 0
        self._role_scripts = {k: list(v) for k, v in (role_scripts or {}).items()}
        self._role_cursors = {k: 0 for k in (role_scripts or {})}
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []
        self._store = CassetteStore(mode="live", run_id=run_id, runs_dir=runs_dir) if runs_dir is not None else None

    @property
    def transcript_path(self) -> Optional[Path]:
        return self._store.transcript_path if self._store is not None else None

    def _next_item(self, messages: list[dict[str, Any]]) -> ScriptItem:
        sys_txt = str(messages[0].get("content", "")) if messages else ""
        with self._lock:
            for role_key, items in self._role_scripts.items():
                if role_key in sys_txt:
                    idx = self._role_cursors[role_key]
                    if idx >= len(items):
                        return make_text_turn(f"{role_key} exhausted script")
                    self._role_cursors[role_key] = idx + 1
                    return items[idx]
            if self._cursor >= len(self._script):
                return make_text_turn("script exhausted")
            item = self._script[self._cursor]
            self._cursor += 1
            return item

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        model: Optional[str] = None,
        temperature: Optional[float | Decimal | str] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[dict[str, Any]] = None,
        seed: Optional[int] = None,
    ) -> ChatResponse:
        with self._lock:
            self.calls.append(
                {
                    "messages": list(messages),
                    "tools": tools,
                    "model": model,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "seed": seed,
                }
            )
        item = self._next_item(messages)
        resp = item(messages, tools) if callable(item) else item
        if self._store is not None:
            env = canonical_request_envelope(
                model=model or resp.model,
                messages=messages,
                tools=tools,
                temperature=Decimal(str(temperature)) if temperature is not None else None,
                max_tokens=max_tokens,
                response_format=response_format,
                seed=seed,
            )
            await self._store.write_transcript(compute_cassette_key(env), env, resp)
        return resp


class FakeVersionBackend:
    """In-memory `VersionBackend` (`src/knowledge/store.py`) for tests that run without qdrant-client.

    Mirrors the Qdrant behaviour the store relies on: payloads round-trip through JSON, scroll orders by point id,
    vector sizes are enforced per collection, and deleting a missing alias fails.
    """

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, tuple[dict[str, list[float]], dict[str, Any]]]] = {}
        self.sizes: dict[str, dict[str, int]] = {}
        self.aliases: dict[str, str] = {}

    def alias_target(self, alias: str) -> str | None:
        return self.aliases.get(alias)

    def list_versions(self, prefix: str) -> list[str]:
        return sorted(n for n in self.collections if n.startswith(prefix))

    def create_version(self, name: str, vector_sizes: dict[str, int]) -> None:
        if name in self.collections:
            raise ValueError(f"collection {name} already exists")
        self.collections[name] = {}
        self.sizes[name] = dict(vector_sizes)

    def upsert(self, name: str, points: list[tuple[str, dict[str, list[float]], dict[str, Any]]]) -> None:
        for pid, vectors, payload in points:
            if {k: len(v) for k, v in vectors.items()} != self.sizes[name]:
                raise ValueError(f"vector sizes of {pid} do not match collection {name}")
            self.collections[name][pid] = (json.loads(json.dumps(vectors)), json.loads(json.dumps(payload)))

    def scroll(self, name: str, *, with_vectors: bool = False) -> list[tuple[str, dict[str, list[float]], dict[str, Any]]]:
        return [
            (pid, dict(vec) if with_vectors else {}, dict(payload))
            for pid, (vec, payload) in sorted(self.collections[name].items())
        ]

    def count(self, name: str) -> int:
        return len(self.collections[name])

    def nearest(self, name: str, vector_name: str, vector: list[float], limit: int) -> list[tuple[str, float]]:
        def cosine(other: list[float]) -> float:
            dot = sum(a * b for a, b in zip(vector, other, strict=True))
            norm = (sum(a * a for a in vector) ** 0.5) * (sum(b * b for b in other) ** 0.5)
            return dot / norm if norm else 0.0

        scored = [(pid, cosine(vec[vector_name])) for pid, (vec, _) in self.collections[name].items()]
        return sorted(scored, key=lambda x: -x[1])[:limit]

    def switch_alias(self, alias: str, new: str, old: str | None) -> None:
        if old is not None and alias not in self.aliases:
            raise ValueError(f"alias {alias} does not exist")
        if new not in self.collections:
            raise ValueError(f"collection {new} does not exist")
        self.aliases[alias] = new

    def delete_version(self, name: str) -> None:
        self.collections.pop(name, None)
        self.sizes.pop(name, None)


class FakeEmbedder:
    """Deterministic stand-in for the bi-encoder: hashed bag of words, L2-normalised, with a call counter."""

    def __init__(self, fingerprint: str = "fake-hash-embedder@1|dim=64|normalized", dim: int = 64) -> None:
        self.fingerprint = fingerprint
        self.dim = dim
        self.documents_encoded = 0
        self.queries_encoded = 0

    def _vector(self, text: str) -> list[float]:
        import hashlib
        import re

        vec = [0.0] * self.dim
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if len(word) > 2:
                vec[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        norm = sum(x * x for x in vec) ** 0.5 or 1.0
        return [x / norm for x in vec]

    def encode_documents(self, texts: list[str]) -> list[list[float]]:
        self.documents_encoded += len(texts)
        return [self._vector(t) for t in texts]

    def encode_query(self, text: str) -> list[float]:
        self.queries_encoded += 1
        return self._vector(text)


class FakeReranker:
    """Stand-in cross-encoder: the logit is the number of query words found in the passage, minus 2."""

    def __init__(self) -> None:
        self.calls = 0

    def scores(self, query: str, texts: list[str]) -> list[float]:
        import re

        self.calls += 1
        words = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2}
        return [float(sum(1 for w in words if w in t.lower())) - 2.0 for t in texts]
