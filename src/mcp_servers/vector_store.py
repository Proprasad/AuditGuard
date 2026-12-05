"""
Qdrant vector store for compliance-kb's dense arm (RAG review D7; required since 2026-12-05).

* `corpus_vectors(index)`: the passage vectors (the bi-encoder's normalised embeddings) and a query encoder.
* `collection_name(...)`: content-addressed (corpus text + vector config), so a changed corpus or encoder never reads
  stale vectors.
* `ingest(client, index)`: idempotent. Points are keyed by `uuid5(passage_id)`, so a re-run creates no duplicates
  and a changed passage is updated in place; points for passages no longer in the corpus are deleted. Payload:
  passage_id, source_type, category, effective_date, doc_title, clause_number (keyword-indexed for pre-filtering).
* `QdrantDenseSearch`: HNSW search with an optional `source_type` pre-filter, returning (corpus position, score).
* `open_client(url)`: `settings.qdrant_url` is an http(s) URL (the Compose server, filled by the `qdrant-ingest` job),
  `:memory:` (default: Qdrant's embedded local mode) or a directory (embedded, persisted). An embedded store belongs
  to this process, so compliance-kb ingests the corpus into it on first use; a server must already be ingested.
* `qdrant_candidates(...)`: the dense candidates compliance-kb ranks with. There is no fallback: an unreachable server,
  a missing collection or missing qdrant-client raises `VectorStoreUnavailable` (and counts
  `auditguard_retrieval_backend_total{component="vector_store",backend="unavailable"}`).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable
from typing import Any, Optional

import httpx
import numpy as np

from src.config import settings
from src.mcp_servers.retrieval_text import on_settings_change, retrieval_settings
from src.observability.metrics import RETRIEVAL_BACKEND_TOTAL

logger = logging.getLogger("auditguard.compliance_kb")
Encoder = Callable[[str], np.ndarray[Any, Any]]
PAYLOAD_KEYWORDS = ("passage_id", "source_type", "category", "effective_date", "doc_title", "clause_number")
_NAMESPACE = uuid.UUID("6f2c1d2e-58f4-4b83-9a43-5d1c3e0b7a11")


class VectorStoreUnavailable(RuntimeError):
    """qdrant-client is missing, the server is unreachable, or the collection is not ingested."""


def point_id(passage_id: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, passage_id))


def corpus_vectors(index: Any) -> tuple[np.ndarray[Any, Any], Encoder, str]:
    """(passage vectors, query encoder, vector-config tag) for the configured bi-encoder (MiniLM by default)."""
    from src.mcp_servers.compliance_kb import _neural_models  # the encoder actually in use (backend override)

    from src.mcp_servers.neural_retrieval import get_neural_retriever

    cfg = retrieval_settings()
    encoder = _neural_models()[0]
    texts = [f"{c.title}. {c.text}" for c in index.clauses]  # as compliance-kb encodes them; no reranker is loaded
    neural = get_neural_retriever(texts, encoder, None, cfg.embedding_query_prefix, cfg.embedding_doc_prefix)
    tag = f"{encoder}|{cfg.embedding_query_prefix}|{cfg.embedding_doc_prefix}"
    return (neural.doc_embeddings().astype(np.float32),
            lambda q: np.asarray(neural.query_embedding(q), np.float32), tag)


def collection_name(prefix: str, index: Any, tag: str) -> str:
    h = hashlib.sha256(tag.encode("utf-8"))
    for c in index.clauses:
        h.update(f"\x1f{c.clause_id}\x1e{c.title}\x1e{c.text}".encode("utf-8"))
    return f"{prefix}_{h.hexdigest()[:12]}"


def _models() -> Any:
    try:
        from qdrant_client import models
    except ImportError as exc:  # optional dependency
        raise VectorStoreUnavailable("install the [rag] extra for qdrant-client") from exc
    return models


def ingest(client: Any, index: Any, prefix: str, *, m: int = 16, ef_construct: int = 200) -> dict[str, Any]:
    """Create (if needed) and upsert the collection for the active dense arm; returns what changed."""
    models = _models()
    docs, _, tag = corpus_vectors(index)
    name = collection_name(prefix, index, tag)
    created = False
    if not client.collection_exists(name):
        client.create_collection(
            name,
            vectors_config=models.VectorParams(size=int(docs.shape[1]), distance=models.Distance.DOT),
            hnsw_config=models.HnswConfigDiff(m=m, ef_construct=ef_construct, full_scan_threshold=10),
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=1),
        )
        for key in ("source_type", "category", "effective_date"):
            client.create_payload_index(name, key, field_schema=models.PayloadSchemaType.KEYWORD)
        created = True
    points = [
        models.PointStruct(
            id=point_id(c.clause_id),
            vector=docs[i].tolist(),
            payload={
                "passage_id": c.clause_id, "source_type": c.source_type, "category": c.category,
                "effective_date": c.effective_date, "doc_title": c.source, "clause_number": c.title,
            },
        )
        for i, c in enumerate(index.clauses)
    ]
    client.upsert(name, points=points, wait=True)
    wanted = {point_id(c.clause_id) for c in index.clauses}
    stale: list[Any] = []
    offset: Optional[Any] = None
    while True:
        batch, offset = client.scroll(name, limit=256, offset=offset, with_payload=False, with_vectors=False)
        stale += [p.id for p in batch if str(p.id) not in wanted]
        if offset is None:
            break
    if stale:
        client.delete(name, points_selector=models.PointIdsList(points=stale), wait=True)
    return {"collection": name, "created": created, "upserted": len(points), "deleted_stale": len(stale),
            "dims": int(docs.shape[1])}


def is_embedded(url: str) -> bool:
    """True for Qdrant's embedded local mode (`:memory:` or a directory), False for an http(s) server."""
    return not url.startswith(("http://", "https://"))


def open_client(url: str) -> Any:
    """A Qdrant client for `url`: a server, `:memory:`, or a local storage directory."""
    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:  # declared in pyproject dependencies; only a broken install lacks it
        raise VectorStoreUnavailable("qdrant-client is not installed") from exc
    if url == ":memory:":
        return QdrantClient(location=":memory:")
    if is_embedded(url):
        return QdrantClient(path=url)
    return QdrantClient(url=url, timeout=10)


class QdrantDenseSearch:
    """Dense candidates from an ingested collection (HNSW), with an optional source_type pre-filter."""

    def __init__(self, client: Any, index: Any, prefix: str, hnsw_ef: int, *, ingest_missing: bool = False) -> None:
        self._models = _models()
        self._client = client
        _, self._encode, tag = corpus_vectors(index)
        self.collection = collection_name(prefix, index, tag)
        if ingest_missing and not client.collection_exists(self.collection):
            ingest(client, index, prefix)
        if not client.collection_exists(self.collection):
            raise VectorStoreUnavailable(f"collection {self.collection} not ingested (run scripts/ingest_corpus.py)")
        self._pos = {c.clause_id: i for i, c in enumerate(index.clauses)}
        self._ef = hnsw_ef

    def search(self, query: str, limit: int, source_type: str = "all") -> list[tuple[int, float]]:
        models = self._models
        flt = None
        if source_type != "all":
            flt = models.Filter(must=[models.FieldCondition(key="source_type",
                                                            match=models.MatchValue(value=source_type))])
        hits = self._client.query_points(
            self.collection, query=self._encode(query).tolist(), limit=limit, query_filter=flt,
            with_payload=["passage_id"], search_params=models.SearchParams(hnsw_ef=self._ef, exact=False),
        ).points
        return [(self._pos[str(h.payload["passage_id"])], float(h.score)) for h in hits
                if h.payload and str(h.payload.get("passage_id")) in self._pos]


_SEARCHERS: dict[tuple[int, str, str], QdrantDenseSearch] = {}
on_settings_change(_SEARCHERS.clear)


def _fallback_errors() -> tuple[type[BaseException], ...]:
    errors: list[type[BaseException]] = [VectorStoreUnavailable, ImportError, OSError, httpx.HTTPError]
    try:
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

        errors += [ResponseHandlingException, UnexpectedResponse]
    except ImportError:  # optional dependency missing: ImportError above already covers it
        pass
    return tuple(errors)


def _searcher(index: Any, prefix: str, hnsw_ef: int) -> QdrantDenseSearch:
    url = settings.qdrant_url
    key = (id(index), url, prefix)
    found = _SEARCHERS.get(key)
    if found is None:
        found = _SEARCHERS[key] = QdrantDenseSearch(open_client(url), index, prefix, hnsw_ef,
                                                    ingest_missing=is_embedded(url))
    return found


def qdrant_candidates(index: Any, query: str, limit: int, source_type: str) -> Optional[list[tuple[int, float]]]:
    """Dense candidates from Qdrant, or None only for an experiment arm that measures `vector_store: numpy`.

    No fallback (owner, 2026-12-05): when Qdrant is unreachable or not ingested, the search fails with
    VectorStoreUnavailable instead of quietly using NumPy."""
    cfg = retrieval_settings()
    if cfg.vector_store != "qdrant":
        return None
    try:
        hits = _searcher(index, cfg.qdrant_collection_prefix, cfg.qdrant_hnsw_ef).search(query, limit, source_type)
    except _fallback_errors() as exc:
        _SEARCHERS.clear()
        logger.error("retrieval.vector_store=qdrant unavailable: %s", exc)
        RETRIEVAL_BACKEND_TOTAL.labels(component="vector_store", backend="unavailable").inc()
        if isinstance(exc, VectorStoreUnavailable):
            raise
        raise VectorStoreUnavailable(f"qdrant unavailable: {exc}") from exc
    RETRIEVAL_BACKEND_TOTAL.labels(component="vector_store", backend="qdrant").inc()
    return hits
