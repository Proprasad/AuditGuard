"""
Qdrant vector store for compliance-kb (RAG review D7). Uses qdrant-client's in-process `:memory:` mode, so no server
is needed; skipped when the optional `[rag]` extra is not installed (keyless CI).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("qdrant_client")

from qdrant_client import QdrantClient  # noqa: E402

from src.mcp_servers import compliance_kb as kb  # noqa: E402
from src.mcp_servers.vector_store import (  # noqa: E402
    QdrantDenseSearch,
    collection_name,
    corpus_vectors,
    ingest,
    point_id,
)

PREFIX = "test_compliance_kb"


@pytest.fixture()
def client() -> Any:
    c = QdrantClient(":memory:")
    yield c
    c.close()


def test_ingest_is_idempotent_and_updates_in_place(client: Any) -> None:
    idx = kb.get_regulatory_index()
    first = ingest(client, idx, PREFIX)
    again = ingest(client, idx, PREFIX)
    assert first["created"] and not again["created"]
    assert client.count(first["collection"]).count == len(idx.clauses) == again["upserted"]
    assert again["deleted_stale"] == 0
    pid = point_id(idx.clauses[0].clause_id)
    assert point_id(idx.clauses[0].clause_id) == pid, "point ids are stable"
    stored = client.retrieve(first["collection"], ids=[pid], with_payload=True)[0].payload
    assert stored["passage_id"] == idx.clauses[0].clause_id and stored["source_type"] in ("regulatory", "internal")


def test_ingest_deletes_points_for_removed_passages(client: Any) -> None:
    from qdrant_client import models

    idx = kb.get_regulatory_index()
    res = ingest(client, idx, PREFIX)
    client.upsert(res["collection"], points=[models.PointStruct(
        id=point_id("REMOVED-PASSAGE"), vector=[0.0] * res["dims"], payload={"passage_id": "REMOVED-PASSAGE"})])
    assert ingest(client, idx, PREFIX)["deleted_stale"] == 1
    assert client.count(res["collection"]).count == len(idx.clauses)


def test_collection_name_tracks_corpus_and_vector_config() -> None:
    idx = kb.get_regulatory_index()
    _, _, tag = corpus_vectors(idx)
    name = collection_name(PREFIX, idx, tag)
    assert name == collection_name(PREFIX, idx, tag)
    assert name != collection_name(PREFIX, idx, tag + "|other-encoder")


def test_qdrant_dense_search_matches_exact_numpy_search(client: Any) -> None:
    idx = kb.get_regulatory_index()
    ingest(client, idx, PREFIX)
    store = QdrantDenseSearch(client, idx, PREFIX, hnsw_ef=256)
    docs, encode, _ = corpus_vectors(idx)
    bench = [json.loads(ln) for ln in Path("eval/retrieval_bench_v2.jsonl").read_text().splitlines() if ln.strip()]
    for q in bench[:30]:
        exact = list(np.argsort(-(docs @ encode(q["query"])), kind="stable")[:20])
        got = [i for i, _ in store.search(q["query"], 20)]
        assert got == [int(i) for i in exact], q["query_id"]


def test_source_type_prefilter(client: Any) -> None:
    idx = kb.get_regulatory_index()
    ingest(client, idx, PREFIX)
    store = QdrantDenseSearch(client, idx, PREFIX, hnsw_ef=256)
    hits = store.search("untrusted memo prompt injection defence", 10, source_type="internal")
    assert hits and all(idx.clauses[i].source_type == "internal" for i, _ in hits)
