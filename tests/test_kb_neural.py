"""
RAG Phase 5 — neural retrieval: bge vectors in the knowledge store, cross-encoder rerank, fingerprints, reuse.

Stand-in models (`tests.fakes.FakeEmbedder` / `FakeReranker`) replace sentence-transformers, so these tests run
without the `[rag]` extra. The last test uses the real models and is skipped where they are not installed.
"""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from eval.retrieval_eval import compare_backends, split_queries
from src.cli import app as cli_app
from src.knowledge import ingest as kb_ingest
from src.knowledge import store
from src.knowledge.store import KnowledgeBaseUnavailable
from src.mcp_servers import compliance_kb, neural_retrieval
from src.mcp_servers.compliance_kb import SearchRegulationsInput
from tests.fakes import FakeEmbedder, FakeReranker, FakeVersionBackend

P38 = "38. Periodic updation of KYC shall be carried out once in every two years for high risk customers."
P38_NEW = "38. Periodic updation of KYC shall be carried out once in every year for high risk customers."


@pytest.fixture
def neural_kb(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[FakeVersionBackend, Path, FakeEmbedder]]:
    backend = FakeVersionBackend()
    embedder = FakeEmbedder()
    monkeypatch.setenv(store.STORE_ENV, "qdrant")
    monkeypatch.setenv(neural_retrieval.BACKEND_ENV, "neural")
    monkeypatch.delenv(store.QDRANT_URL_ENV, raising=False)
    sources = tmp_path / "sources"
    sources.mkdir()
    cfg = store.kb_policy().model_copy(update={"source_dirs": [str(sources)]})
    monkeypatch.setattr(store, "kb_policy", lambda: cfg)
    monkeypatch.setattr(store, "audit_log_path", lambda: tmp_path / "kb" / "runs.jsonl")
    store.set_backend(backend)
    neural_retrieval.set_models(embedder, FakeReranker())
    compliance_kb.reset_regulatory_index()
    yield backend, sources, embedder
    neural_retrieval.set_models(None)
    store.set_backend(None)
    monkeypatch.undo()
    compliance_kb.reset_regulatory_index()


def _doc(sources: Path, body: str) -> None:
    (sources / "md.html").write_text(f"<h1>Chapter VI Periodic Updation</h1><p>{body}</p>", encoding="utf-8")
    meta = {"doc_key": "RBIMD", "format": "html", "title": "RBI MD", "source_type": "regulatory", "category": "edd"}
    (sources / "md.html.meta.yaml").write_text(json.dumps(meta), encoding="utf-8")


def _search(query: str, mode: str = "hybrid_rrf_rerank") -> Any:
    return compliance_kb._sync_search_regulations(SearchRegulationsInput(query=query, mode=mode))  # type: ignore[arg-type]


def test_ingest_stores_bge_vectors_with_the_model_fingerprint(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder],
) -> None:
    backend, _, embedder = neural_kb
    report = kb_ingest.ingest()
    n = report["chunks"]
    assert report["embedding"] == {"model": embedder.fingerprint, "encoded": n, "reused": 0}
    assert backend.sizes["compliance_kb__v1"] == {"lsa": 96, "bge": embedder.dim}
    assert store.vector_fingerprint("compliance_kb__v1", "bge") == embedder.fingerprint
    assert kb_ingest.validate_published()["problems"] == []


def test_search_takes_dense_candidates_from_the_store_and_reranks_with_the_cross_encoder(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, _, embedder = neural_kb
    kb_ingest.ingest()
    calls: list[str] = []
    real = backend.nearest
    monkeypatch.setattr(backend, "nearest", lambda n, v, q, k: calls.append(v) or real(n, v, q, k))
    out = _search("Principal Officer furnishes suspicious transaction reports to FIU-IND within seven working days")
    assert calls == ["bge"] and out.clauses and not out.abstained
    assert any(c.clause_id.startswith("PMLR-2005-R8") for c in out.clauses[:3])
    assert all(0.0 < c.relevance_score < 1.0 for c in out.clauses), "cross-encoder scores are sigmoid-mapped"
    dense = _search("suspicious transaction report filing deadline FIU-IND", mode="dense_only")
    assert dense.clauses and embedder.documents_encoded == len(store.all_points("compliance_kb__v1"))


def test_abstention_still_uses_the_calibrated_builtin_signals(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder],
) -> None:
    kb_ingest.ingest()
    out = _search("How do I bake a chocolate cake?")
    assert out.abstained and out.clauses == []


def test_unchanged_chunks_reuse_their_vectors(neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder]) -> None:
    _, sources, _ = neural_kb
    _doc(sources, P38)
    total = kb_ingest.ingest()["embedding"]["encoded"]
    assert kb_ingest.ingest()["status"] == "unchanged"
    _doc(sources, P38_NEW)
    report = kb_ingest.ingest()
    assert report["changes"]["revised"] == ["KB-RBIMD-P38-01-R2"]
    assert report["embedding"]["encoded"] == 1 and report["embedding"]["reused"] == total
    assert "KB-RBIMD-P38-01-R2" in [c.clause_id for c in _search("periodic updation of KYC every year high risk").clauses]


def test_a_different_embedding_model_is_refused_until_reindexed(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder],
) -> None:
    kb_ingest.ingest()
    other = FakeEmbedder(fingerprint="fake-hash-embedder@2|dim=64|normalized")
    neural_retrieval.set_models(other, FakeReranker())
    compliance_kb.reset_regulatory_index()
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        _search("STR filing deadline Principal Officer")
    assert err.value.code == "KB_EMBEDDING_MISMATCH"
    report = kb_ingest.ingest()
    assert report["status"] == "published" and report["embedding"]["reused"] == 0, "a model change re-embeds all"
    assert _search("STR filing deadline Principal Officer").clauses


def test_a_builtin_published_version_is_refused_by_the_neural_backend(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, _, _ = neural_kb
    monkeypatch.setenv(neural_retrieval.BACKEND_ENV, "builtin")
    kb_ingest.ingest()
    assert backend.sizes["compliance_kb__v1"] == {"lsa": 96}
    monkeypatch.setenv(neural_retrieval.BACKEND_ENV, "neural")
    compliance_kb.reset_regulatory_index()
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        compliance_kb.ensure_ready()
    assert err.value.code == "KB_EMBEDDING_MISMATCH" and "no bge vectors" in str(err.value)


def test_reindex_re_embeds_everything_and_publishes(neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder]) -> None:
    first = kb_ingest.ingest()
    res = CliRunner().invoke(cli_app, ["kb", "reindex"])
    assert res.exit_code == 0, res.output
    report = json.loads(res.stdout)
    assert report["version"] == "compliance_kb__v2" and report["embedding"]["encoded"] == first["chunks"]


def test_serving_after_a_restart_embeds_only_queries(neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder]) -> None:
    backend, _, _ = neural_kb
    kb_ingest.ingest()
    fresh = FakeEmbedder()
    store.set_backend(None)
    store.set_backend(backend)
    neural_retrieval.set_models(fresh, FakeReranker())
    compliance_kb.reset_regulatory_index()
    assert _search("STR filing deadline Principal Officer").clauses
    assert fresh.documents_encoded == 0 and fresh.queries_encoded >= 1


def test_embedding_failure_keeps_the_published_version(
    neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder], monkeypatch: pytest.MonkeyPatch
) -> None:
    backend, sources, embedder = neural_kb
    kb_ingest.ingest()
    _doc(sources, P38)

    def broken(_texts: list[str]) -> list[list[float]]:
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(embedder, "encode_documents", broken)
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        kb_ingest.ingest()
    assert err.value.code == "KB_BACKEND_UNAVAILABLE"
    assert backend.alias_target("compliance_kb") == "compliance_kb__v1" and list(backend.collections) == ["compliance_kb__v1"]


def test_models_that_cannot_load_fail_loudly(neural_kb: tuple[FakeVersionBackend, Path, FakeEmbedder], monkeypatch: pytest.MonkeyPatch) -> None:
    neural_retrieval.set_models(None)

    def unavailable() -> Any:
        raise neural_retrieval.NeuralBackendUnavailable("install the [rag] extra")

    monkeypatch.setattr(neural_retrieval, "get_models", unavailable)
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        kb_ingest.ingest()
    assert err.value.code == "KB_BACKEND_UNAVAILABLE"


def test_unknown_backend_value_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(neural_retrieval.BACKEND_ENV, "nueral")
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        neural_retrieval.active_backend()
    assert err.value.code == "KB_BACKEND_UNAVAILABLE"


def test_legacy_file_store_with_neural_backend_embeds_in_memory_once(monkeypatch: pytest.MonkeyPatch) -> None:
    embedder = FakeEmbedder()
    neural_retrieval.set_models(embedder, FakeReranker())
    monkeypatch.setenv(neural_retrieval.BACKEND_ENV, "neural")
    compliance_kb.reset_regulatory_index()
    try:
        assert _search("STR filing deadline Principal Officer").clauses
        assert _search("record retention period five years").clauses
        assert embedder.documents_encoded == len(compliance_kb.get_regulatory_index().clauses)
    finally:
        neural_retrieval.set_models(None)
        compliance_kb.reset_regulatory_index()


def test_embedding_text_matches_the_served_clause_title() -> None:
    idx = compliance_kb.get_regulatory_index()
    records = [json.loads(line) for line in store.legacy_corpus_path().read_text(encoding="utf-8").splitlines() if line]
    assert [neural_retrieval.embedding_text(r) for r in records] == [f"{c.title}. {c.text}" for c in idx.clauses]


def test_frozen_split_is_deterministic_and_disjoint() -> None:
    queries = [json.loads(line) for line in Path("eval/retrieval_bench_v2.jsonl").read_text(encoding="utf-8").splitlines() if line]
    tune, test = split_queries(queries, "tune"), split_queries(queries, "test")
    assert (len(tune), len(test)) == (49, 61)
    assert {q["query_id"] for q in tune}.isdisjoint({q["query_id"] for q in test})
    assert split_queries(list(reversed(queries)), "test") == list(reversed(test))
    with pytest.raises(ValueError):
        split_queries(queries, "holdout")


def test_backend_comparison_applies_the_preregistered_rule() -> None:
    neural_retrieval.set_models(FakeEmbedder(), FakeReranker())
    compliance_kb.reset_regulatory_index()
    try:
        result = compare_backends(split="test")
    finally:
        neural_retrieval.set_models(None)
        compliance_kb.reset_regulatory_index()
    assert result["n_queries"] == 61 and result["decision"] in ("adopt_neural", "keep_builtin")
    assert set(result["neural_minus_builtin"]) == {"hit_at_1", "recall_at_5"}
    assert result["neural"]["abstain_f1"] == result["builtin"]["abstain_f1"], "abstention is the same in both"
    assert neural_retrieval.active_backend() == "builtin", "the comparison restores the backend"


def test_cli_split_option() -> None:
    res = CliRunner().invoke(cli_app, ["retrieval-bench", "--split", "test"])
    assert res.exit_code == 0 and "61 queries" in res.stdout
    assert CliRunner().invoke(cli_app, ["retrieval-bench", "--split", "nope"]).exit_code == 2


def test_real_models_round_trip() -> None:
    pytest.importorskip("sentence_transformers")
    embedder, reranker = neural_retrieval.get_models()
    vec = embedder.encode_query("suspicious transaction report")
    assert len(vec) == embedder.dim and abs(sum(x * x for x in vec) - 1.0) < 1e-3
    assert len(reranker.scores("STR deadline", ["File within seven days.", "Bake for 20 minutes."])) == 2
