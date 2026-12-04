"""
R8: vector-store parity (RAG review). Qdrant HNSW vs the NumPy exact dense search compliance-kb uses.

For one dense encoder, every passage vector is upserted into a Qdrant collection (HNSW, dot product; the builtin LSA
blend `svd·w_svd + subword·w_sub` is stored as one concatenated vector scaled by sqrt(weight), so the dot product
reproduces it exactly). Each benchmark query is searched in Qdrant and with NumPy; the report counts queries whose
top-`depth` passage IDs (the dense candidate depth RRF consumes) are identical, plus per-query latency.

    python -m eval.retrieval_vector_parity --url http://127.0.0.1:6334 --encoder builtin
    python -m eval.retrieval_vector_parity --url http://127.0.0.1:6334 --encoder BAAI/bge-small-en-v1.5 \
        --query-prefix "Represent this sentence for searching relevant passages: "
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

from eval.retrieval_experiments import arm_policy, load_queries
from src.mcp_servers import compliance_kb as kb
from src.mcp_servers.retrieval_text import retrieval_settings, set_retrieval_override


def _builtin_vectors(idx: Any) -> tuple[np.ndarray[Any, Any], Any]:
    blend = retrieval_settings().dense_blend
    ws, wt = math.sqrt(float(blend.svd)), math.sqrt(float(blend.subword))
    docs = np.hstack([idx.doc_dense_matrix * ws, idx.tfidf_unit * wt]).astype(np.float32)

    def encode(query: str) -> np.ndarray[Any, Any]:
        q_dense, q_unit = idx._encode_query_dense(query)
        return np.concatenate([q_dense * ws, q_unit * wt]).astype(np.float32)

    return docs, encode


def _neural_vectors(idx: Any) -> tuple[np.ndarray[Any, Any], Any]:
    neural = idx._neural()
    if neural is None or not neural.has_encoder:
        raise SystemExit("encoder unavailable: install the [rag] extra")
    return neural.doc_embeddings().astype(np.float32), lambda q: np.asarray(neural.query_embedding(q), np.float32)


def run_parity(url: str, encoder: str, query_prefix: str, doc_prefix: str, depth: int, ef: int) -> dict[str, Any]:
    from qdrant_client import QdrantClient, models

    set_retrieval_override(arm_policy({"dense_encoder": encoder, "embedding_query_prefix": query_prefix,
                                       "embedding_doc_prefix": doc_prefix}))
    try:
        idx = kb.get_regulatory_index()
        docs, encode = _builtin_vectors(idx) if encoder == "builtin" else _neural_vectors(idx)
        ids = [c.clause_id for c in idx.clauses]
        client = QdrantClient(url=url, timeout=30)
        name = "rag_review_parity"
        if client.collection_exists(name):
            client.delete_collection(name)
        client.create_collection(
            name,
            vectors_config=models.VectorParams(size=docs.shape[1], distance=models.Distance.DOT),
            hnsw_config=models.HnswConfigDiff(m=16, ef_construct=200, full_scan_threshold=10),
            # Index even this small collection, so the searches below go through the HNSW graph, not a plain scan.
            optimizers_config=models.OptimizersConfigDiff(indexing_threshold=1),
        )
        client.upsert(name, points=[
            models.PointStruct(id=i, vector=docs[i].tolist(), payload={"passage_id": ids[i]}) for i in range(len(ids))
        ], wait=True)
        deadline = time.monotonic() + 120
        while client.get_collection(name).status != models.CollectionStatus.GREEN:
            if time.monotonic() > deadline:
                raise SystemExit("Qdrant did not finish building the HNSW index within 120 s")
            time.sleep(0.5)
        indexed = int(client.get_collection(name).indexed_vectors_count or 0)
        same, mismatches, q_ms, np_ms = 0, [], [], []
        for q in load_queries():
            qv = encode(str(q["query"]))
            t0 = time.perf_counter()
            exact = list(np.argsort(-(docs @ qv), kind="stable")[:depth])
            np_ms.append((time.perf_counter() - t0) * 1000)
            t1 = time.perf_counter()
            hits = client.query_points(name, query=qv.tolist(), limit=depth,
                                       search_params=models.SearchParams(hnsw_ef=ef, exact=False)).points
            q_ms.append((time.perf_counter() - t1) * 1000)
            got = [int(h.id) for h in hits]
            if got == [int(i) for i in exact]:
                same += 1
            elif set(got) == {int(i) for i in exact}:  # same set, different order (near-ties)
                mismatches.append({"query_id": q["query_id"], "kind": "order"})
            else:
                mismatches.append({"query_id": q["query_id"], "kind": "set"})
        client.delete_collection(name)
    finally:
        set_retrieval_override(None)
    return {
        "encoder": encoder, "depth": depth, "hnsw_ef": ef, "n_queries": len(q_ms), "identical": same,
        "order_only_mismatch": sum(1 for m in mismatches if m["kind"] == "order"),
        "set_mismatch": sum(1 for m in mismatches if m["kind"] == "set"), "mismatches": mismatches,
        "qdrant_p50_ms": round(float(np.percentile(q_ms, 50)), 2),
        "qdrant_p95_ms": round(float(np.percentile(q_ms, 95)), 2),
        "numpy_p50_ms": round(float(np.percentile(np_ms, 50)), 3),
        "numpy_p95_ms": round(float(np.percentile(np_ms, 95)), 3),
        "dims": int(docs.shape[1]), "hnsw_indexed_vectors": indexed,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:6334")
    p.add_argument("--encoder", default="builtin")
    p.add_argument("--query-prefix", default="")
    p.add_argument("--doc-prefix", default="")
    p.add_argument("--depth", type=int, default=20)
    p.add_argument("--ef", type=int, default=256)
    p.add_argument("--output", default=None)
    a = p.parse_args()
    res = run_parity(a.url, a.encoder, a.query_prefix, a.doc_prefix, a.depth, a.ef)
    if a.output:
        Path(a.output).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "mismatches"}, indent=1))


if __name__ == "__main__":
    main()
