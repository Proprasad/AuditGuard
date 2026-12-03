"""
Neural retrieval for compliance-kb (audit AG-07; RAG Phase 5): a bi-encoder for dense candidates and a
cross-encoder for the final rerank, from the `[rag]` extra (`sentence-transformers`).

Backend: `active_backend()` is the benchmark override (`set_backend_override`), else `AUDITGUARD_RETRIEVAL_BACKEND`,
else `retrieval.backend` (default `builtin`). Unknown values fail loudly.

Two serving paths, decided by the knowledge store (`src/knowledge/store.py`):
  * qdrant store: document vectors are computed once, at ingest (`embed_payloads`), and stored as the named vector
    `bge` together with the model fingerprint. A search embeds only the query and asks the store for the nearest
    points. A published version embedded by another model (or not embedded) is refused: `KB_EMBEDDING_MISMATCH`.
  * legacy_file store: there is no vector store, so the corpus is embedded in memory once per process.
In both, abstention keeps the calibrated builtin signals, so no threshold is tuned on the benchmark. When the
models cannot be loaded, `NeuralBackendUnavailable` is raised and compliance-kb reports `KB_BACKEND_UNAVAILABLE`.
Tests install stand-in models with `set_models`.
"""

from __future__ import annotations

import hashlib
import math
import os
import threading
from typing import Any, Protocol

import numpy as np

from src.config import get_policy
from src.knowledge import store
from src.knowledge.store import KnowledgeBaseUnavailable

BACKEND_ENV = "AUDITGUARD_RETRIEVAL_BACKEND"
BACKENDS = ("builtin", "neural")
VECTOR_NAME = "bge"
_LOCK = threading.Lock()
_BACKEND_OVERRIDE: str | None = None
_MODELS: tuple[tuple[str, str, str, str], Embedder, Reranker] | None = None
_RETRIEVERS: dict[tuple[Any, ...], Any] = {}


class NeuralBackendUnavailable(RuntimeError):
    """The `[rag]` extra (sentence-transformers) is not installed or a model could not be loaded."""


class Embedder(Protocol):
    fingerprint: str
    dim: int

    def encode_documents(self, texts: list[str]) -> list[list[float]]: ...

    def encode_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def scores(self, query: str, texts: list[str]) -> list[float]: ...


def set_backend_override(backend: str | None) -> None:
    """Process-level override of the retrieval backend (`retrieval-bench --backend`, CI gates)."""
    global _BACKEND_OVERRIDE
    _BACKEND_OVERRIDE = backend


def active_backend() -> str:
    """The backend that serves searches: override, then `AUDITGUARD_RETRIEVAL_BACKEND`, then `retrieval.backend`."""
    backend = _BACKEND_OVERRIDE or os.getenv(BACKEND_ENV) or get_policy().retrieval.backend
    if backend not in BACKENDS:
        raise KnowledgeBaseUnavailable(
            "KB_BACKEND_UNAVAILABLE", f"unknown retrieval backend {backend!r} ({BACKEND_ENV})"
        )
    return backend


class SentenceTransformerEmbedder:
    """L2-normalised sentence-transformers embeddings; the query gets the configured instruction prefix."""

    def __init__(self, model: str, revision: str, query_prefix: str) -> None:
        from sentence_transformers import SentenceTransformer

        self._model: Any = SentenceTransformer(model, device="cpu", revision=revision or None)
        self._prefix = query_prefix
        self.dim = int(self._model.get_sentence_embedding_dimension())
        prefix_sha = hashlib.sha256(query_prefix.encode("utf-8")).hexdigest()[:8]
        self.fingerprint = f"{model}@{revision or 'unpinned'}|dim={self.dim}|normalized|prefix={prefix_sha}"

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vecs = self._model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False, batch_size=32
        )
        return [[float(x) for x in row] for row in np.asarray(vecs)]

    def encode_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts) if texts else []

    def encode_query(self, text: str) -> list[float]:
        return self._encode([self._prefix + text])[0]


class CrossEncoderReranker:
    def __init__(self, model: str) -> None:
        from sentence_transformers import CrossEncoder

        self._model: Any = CrossEncoder(model, device="cpu")

    def scores(self, query: str, texts: list[str]) -> list[float]:
        return [float(s) for s in self._model.predict([(query, t) for t in texts], show_progress_bar=False)]


def get_models() -> tuple[Embedder, Reranker]:
    """The configured bi-encoder and cross-encoder, loaded once per process."""
    global _MODELS
    cfg = get_policy().retrieval
    key = (cfg.embedding_model, cfg.embedding_revision, cfg.reranker_model, cfg.embedding_query_prefix)
    with _LOCK:
        if _MODELS is None or _MODELS[0] != key:
            try:
                embedder = SentenceTransformerEmbedder(
                    cfg.embedding_model, cfg.embedding_revision, cfg.embedding_query_prefix
                )
                reranker = CrossEncoderReranker(cfg.reranker_model)
            except ImportError as exc:  # optional dependency
                raise NeuralBackendUnavailable("install the [rag] extra: pip install -e '.[rag]'") from exc
            except (OSError, ValueError) as exc:  # model download/load failure
                raise NeuralBackendUnavailable(f"could not load retrieval models: {exc}") from exc
            _MODELS = (key, embedder, reranker)
        return _MODELS[1], _MODELS[2]


def set_models(embedder: Embedder | None, reranker: Reranker | None = None) -> None:
    """Install stand-in models (tests), or `None` to load the configured ones again."""
    global _MODELS
    with _LOCK:
        _RETRIEVERS.clear()
        if embedder is None or reranker is None:
            _MODELS = None
            return
        cfg = get_policy().retrieval
        key = (cfg.embedding_model, cfg.embedding_revision, cfg.reranker_model, cfg.embedding_query_prefix)
        _MODELS = (key, embedder, reranker)


def embedding_text(record: dict[str, Any]) -> str:
    """The text embedded for a passage record: `"{title}. {text}"`, title exactly as compliance-kb builds it."""
    title = f"{record.get('doc_title', '')} ({record.get('clause_number', '')})".strip()
    return f"{title}. {record.get('text', '')}"


def _sigmoid_ranked(candidates: list[int], logits: list[float]) -> list[tuple[int, float]]:
    scored = [(i, round(1.0 / (1.0 + math.exp(-s)), 4)) for i, s in zip(candidates, logits, strict=True)]
    return sorted(scored, key=lambda x: -x[1])


class NeuralRetriever:
    """legacy_file store: the corpus embedded in memory (no vector store)."""

    def __init__(self, texts: list[str], embedder: Embedder, reranker: Reranker) -> None:
        self._texts = texts
        self._embedder, self._reranker = embedder, reranker
        self._doc = np.asarray(embedder.encode_documents(texts), dtype=np.float32)

    def dense_scores_all(self, query: str) -> list[float]:
        q = np.asarray(self._embedder.encode_query(query), dtype=np.float32)
        return [float(x) for x in self._doc @ q]

    def rerank(self, query: str, candidates: list[int]) -> list[tuple[int, float]]:
        if not candidates:
            return []
        return _sigmoid_ranked(candidates, self._reranker.scores(query, [self._texts[i] for i in candidates]))


class StoreRetriever:
    """qdrant store: dense candidates come from the published version's `bge` vectors via the vector store."""

    def __init__(self, items: list[tuple[str, str]], embedder: Embedder, reranker: Reranker) -> None:
        version = store.active_version()
        published = store.vector_fingerprint(version, VECTOR_NAME) if version else None
        if published is None:
            raise KnowledgeBaseUnavailable(
                "KB_EMBEDDING_MISMATCH",
                f"{version!r} has no {VECTOR_NAME} vectors; run `kb ingest` with the neural backend",
            )
        if published != embedder.fingerprint:
            raise KnowledgeBaseUnavailable(
                "KB_EMBEDDING_MISMATCH",
                f"{version!r} was embedded with {published!r}, configured {embedder.fingerprint!r}; run `kb reindex`",
            )
        self._version = str(version)
        self._texts = [text for _, text in items]
        self._index = {cid: i for i, (cid, _) in enumerate(items)}
        self._served = store.served_point_ids(self._version)
        self._unserved = store.point_count(self._version) - len(self._served)
        self._embedder, self._reranker = embedder, reranker

    def dense_scores_all(self, query: str) -> list[float]:
        """Cosine scores of the nearest served points (0.0 for the rest), from the vector store."""
        limit = get_policy().retrieval.top_k_dense * 5 + self._unserved  # history points may rank first
        hits = store.nearest(self._version, VECTOR_NAME, self._embedder.encode_query(query), limit)
        scores = [0.0] * len(self._texts)
        for pid, score in hits:
            idx = self._index.get(self._served.get(pid, ""))
            if idx is not None:
                scores[idx] = float(score)
        return scores

    def rerank(self, query: str, candidates: list[int]) -> list[tuple[int, float]]:
        if not candidates:
            return []
        return _sigmoid_ranked(candidates, self._reranker.scores(query, [self._texts[i] for i in candidates]))


def get_neural_retriever(items: list[tuple[str, str]], *_legacy_args: Any) -> Any:
    """Process-wide cached retriever for the served clauses `[(clause_id, embedding text), ...]`."""
    embedder, reranker = get_models()
    if store.store_kind() == "qdrant":
        key: tuple[Any, ...] = ("store", store.serving_key(), embedder.fingerprint, len(items))
    else:
        key = ("memory", hash(tuple(text for _, text in items)), embedder.fingerprint)
    with _LOCK:
        cached = _RETRIEVERS.get(key)
    if cached is not None:
        return cached
    retriever: Any = (
        StoreRetriever(items, embedder, reranker)
        if key[0] == "store"
        else NeuralRetriever([t for _, t in items], embedder, reranker)
    )
    with _LOCK:
        _RETRIEVERS.clear()  # one corpus version is served at a time
        _RETRIEVERS[key] = retriever
    return retriever


def embed_payloads(
    payloads: list[dict[str, Any]],
    ids: list[str],
    previous: dict[str, dict[str, list[float]]],
    previous_fingerprint: str | None,
    *,
    reuse: bool,
) -> tuple[list[list[float]], str, int]:
    """`bge` vectors for every point of a new version: (vectors in payload order, fingerprint, newly encoded count).

    A point whose ID (chunk ID + text hash) existed in the previous version with this model's vectors reuses them,
    unless `reuse` is False (`kb reindex`).
    """
    embedder, _ = get_models()
    same_model = previous_fingerprint == embedder.fingerprint
    out: list[list[float] | None] = []
    todo: list[int] = []
    for i, pid in enumerate(ids):
        old = previous.get(pid, {}).get(VECTOR_NAME)
        if reuse and same_model and old is not None and len(old) == embedder.dim:
            out.append(list(old))
        else:
            out.append(None)
            todo.append(i)
    encoded = embedder.encode_documents([embedding_text(payloads[i]["record"]) for i in todo])
    for i, vec in zip(todo, encoded, strict=True):
        out[i] = vec
    return [v if v is not None else [] for v in out], embedder.fingerprint, len(todo)
