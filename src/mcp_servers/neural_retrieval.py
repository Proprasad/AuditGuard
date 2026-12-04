"""
Neural retrieval models for compliance-kb (audit AG-07, RAG review Wave 1).

Two independent, optional pieces, each loaded once per process and cached:
  * a sentence-transformers bi-encoder for the dense arm (L2-normalised cosine; asymmetric query / passage prefixes);
  * a cross-encoder for the final rerank of the RRF shortlist (logits mapped to 0..1 with a sigmoid).
They are selected by `retrieval.dense_encoder` / `retrieval.reranker`, or both at once by `retrieval.backend: neural`
(`embedding_model` + `reranker_model`). Abstention stays on the calibrated builtin signals unless
`retrieval.abstention_signal: reranker`. Needs the `[rag]` extra; when it is missing or a model cannot load,
`NeuralBackendUnavailable` is raised and compliance-kb falls back to the builtin path with one warning.
"""

from __future__ import annotations

import math
import threading
from typing import Any, Optional

import numpy as np

_LOCK = threading.Lock()
_ENCODERS: dict[tuple[str, int, str], _Encoder] = {}
_CROSS: dict[str, Any] = {}
_COMBINED: dict[tuple[Optional[str], Optional[str], int, str, str], NeuralRetriever] = {}


class NeuralBackendUnavailable(RuntimeError):
    """The `[rag]` extra (sentence-transformers) is not installed or a model could not be loaded."""


def _st() -> Any:
    try:
        import sentence_transformers
    except ImportError as exc:  # optional dependency
        raise NeuralBackendUnavailable("install the [rag] extra: pip install -e '.[rag]'") from exc
    return sentence_transformers


class _Encoder:
    def __init__(self, model: str, texts: list[str], doc_prefix: str) -> None:
        self.model: Any = _st().SentenceTransformer(model, device="cpu")
        self.doc = np.asarray(
            self.model.encode(
                [doc_prefix + t for t in texts], normalize_embeddings=True, convert_to_numpy=True,
                show_progress_bar=False,
            )
        )

    def query_vector(self, query: str, prefix: str) -> np.ndarray[Any, Any]:
        q = self.model.encode([prefix + query], normalize_embeddings=True, convert_to_numpy=True)
        vec: np.ndarray[Any, Any] = np.asarray(q)[0]
        return vec


def _encoder(model: str, texts: list[str], doc_prefix: str) -> _Encoder:
    key = (model, hash(tuple(texts)), doc_prefix)
    if key not in _ENCODERS:
        _ENCODERS[key] = _Encoder(model, texts, doc_prefix)
    return _ENCODERS[key]


def _cross_encoder(model: str) -> Any:
    if model not in _CROSS:
        _CROSS[model] = _st().CrossEncoder(model, device="cpu")
    return _CROSS[model]


class NeuralRetriever:
    """Dense scores and/or cross-encoder reranking over one corpus; either part may be absent."""

    def __init__(
        self,
        texts: list[str],
        embedding_model: Optional[str],
        reranker_model: Optional[str],
        query_prefix: str = "",
        doc_prefix: str = "",
    ) -> None:
        self._texts = texts
        self._prefix = query_prefix
        self._enc = _encoder(embedding_model, texts, doc_prefix) if embedding_model else None
        self._reranker = _cross_encoder(reranker_model) if reranker_model else None

    @property
    def has_encoder(self) -> bool:
        return self._enc is not None

    @property
    def has_reranker(self) -> bool:
        return self._reranker is not None

    def dense_scores_all(self, query: str) -> list[float]:
        if self._enc is None:
            raise NeuralBackendUnavailable("no dense encoder configured")
        return [float(x) for x in self._enc.doc @ self._enc.query_vector(query, self._prefix)]

    def query_embedding(self, query: str) -> list[float]:
        """The normalised query vector (vector-store search uses it)."""
        if self._enc is None:
            raise NeuralBackendUnavailable("no dense encoder configured")
        return [float(x) for x in self._enc.query_vector(query, self._prefix)]

    def doc_embeddings(self) -> np.ndarray[Any, Any]:
        if self._enc is None:
            raise NeuralBackendUnavailable("no dense encoder configured")
        return self._enc.doc

    def rerank(self, query: str, candidates: list[int]) -> list[tuple[int, float]]:
        if not candidates:
            return []
        if self._reranker is None:
            raise NeuralBackendUnavailable("no cross-encoder configured")
        logits = self._reranker.predict([(query, self._texts[i]) for i in candidates], show_progress_bar=False)
        scored = [(i, round(1.0 / (1.0 + math.exp(-float(s))), 4)) for i, s in zip(candidates, logits, strict=True)]
        return sorted(scored, key=lambda x: -x[1])


def get_neural_retriever(
    texts: list[str],
    embedding_model: Optional[str],
    reranker_model: Optional[str],
    query_prefix: str = "",
    doc_prefix: str = "",
) -> NeuralRetriever:
    """Process-wide cached retriever: each model and the corpus embeddings load once per process."""
    key = (embedding_model, reranker_model, hash(tuple(texts)), query_prefix, doc_prefix)
    with _LOCK:
        if key not in _COMBINED:
            try:
                _COMBINED[key] = NeuralRetriever(texts, embedding_model, reranker_model, query_prefix, doc_prefix)
            except (OSError, ValueError) as exc:  # model download/load failure
                raise NeuralBackendUnavailable(f"could not load retrieval models: {exc}") from exc
        return _COMBINED[key]
