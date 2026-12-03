"""
RAG Phase 2 — published knowledge store and legacy-corpus ingestion (`src/knowledge/`).

Most tests drive the store through `tests.fakes.FakeVersionBackend`, so they run without qdrant-client. The tests at
the end use the real client (`QdrantClient(":memory:")`) and are skipped where qdrant-client is not installed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from src.cli import app as cli_app
from src.knowledge import ingest as kb_ingest
from src.knowledge import store
from src.knowledge.store import KnowledgeBaseUnavailable
from src.mcp_servers import compliance_kb
from src.mcp_servers.client import call_mcp_tool
from src.mcp_servers.compliance_kb import SearchRegulationsInput
from tests.fakes import FakeVersionBackend

LEGACY = Path("data/regulatory_corpus/indian_aml_corpus.jsonl")
BENCH = Path("eval/retrieval_bench_v2.jsonl")
MODES = ("bm25_only", "dense_only", "hybrid_rrf", "hybrid_rrf_rerank")


def _legacy_records() -> list[dict[str, Any]]:
    return [json.loads(line) for line in LEGACY.read_text(encoding="utf-8").splitlines() if line.strip()]


def _bench_queries() -> list[str]:
    return [json.loads(line)["query"] for line in BENCH.read_text(encoding="utf-8").splitlines() if line.strip()]


def _search_snapshot(queries: list[str]) -> dict[str, Any]:
    """Search outputs, minus `kb_version` (which names the store's own version and so differs between stores)."""
    return {
        f"{mode}|{q}": compliance_kb._sync_search_regulations(SearchRegulationsInput(query=q, mode=mode)).model_dump(
            exclude={"kb_version"}
        )
        for mode in MODES
        for q in queries
    }


@pytest.fixture
def qdrant_kb(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[FakeVersionBackend]:
    """The qdrant store kind over an in-memory backend, embedded mode, audit log and source dir under tmp_path."""
    backend = FakeVersionBackend()
    monkeypatch.setenv(store.STORE_ENV, "qdrant")
    monkeypatch.delenv(store.QDRANT_URL_ENV, raising=False)
    sources = tmp_path / "sources"
    sources.mkdir()
    cfg = store.kb_policy().model_copy(update={"source_dirs": [str(sources)]})
    monkeypatch.setattr(store, "kb_policy", lambda: cfg)
    monkeypatch.setattr(store, "audit_log_path", lambda: tmp_path / "runs.jsonl")
    store.set_backend(backend)
    compliance_kb.reset_regulatory_index()
    yield backend
    store.set_backend(None)
    monkeypatch.undo()
    compliance_kb.reset_regulatory_index()


def _add_source(
    root: Path, name: str, records: list[dict[str, Any]], **sidecar: Any
) -> Callable[[list[dict[str, Any]]], None]:
    """Write `<root>/<name>` (JSONL passages) and its sidecar; returns a function that rewrites the records."""
    path = root / name
    meta = {"doc_key": "TESTSOP", "format": "jsonl_passages", "title": "Test SOP", "source_type": "internal", **sidecar}

    def write(recs: list[dict[str, Any]]) -> None:
        path.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")

    write(records)
    path.with_name(name + ".meta.yaml").write_text(json.dumps(meta), encoding="utf-8")  # JSON is valid YAML
    return write


EXTRA = {
    "passage_id": "SOP-TEST-001",
    "doc_title": "Test SOP",
    "clause_number": "1",
    "category": "governance",
    "source_type": "internal",
    "text": "Quarterly dormant account reactivation review checklist for the compliance desk.",
}


# --------------------------------------------------------------------------- default legacy_file store


def test_legacy_file_store_is_the_default_and_reads_the_committed_corpus() -> None:
    assert store.store_kind() == "legacy_file"
    version, records = store.load_published_records()
    assert version.startswith("legacy_file:")
    assert [{k: v for k, v in r.items() if k != "_provenance"} for r in records] == _legacy_records()
    assert {r["_provenance"]["doc_id"] for r in records} == {"LEGACYV2"}
    assert store.published_category_map() == {r["passage_id"]: r["category"] for r in _legacy_records()}


def test_verifier_catalog_is_the_store_catalog() -> None:
    from src.core.verifier_patterns import load_corpus_category_map

    assert load_corpus_category_map() == store.published_category_map()
    assert len(load_corpus_category_map()) == len(_legacy_records())


def test_every_legacy_passage_id_passes_all_verifier_id_rules() -> None:
    assert [r["passage_id"] for r in _legacy_records() if kb_ingest.citation_id_problem(r["passage_id"])] == []
    assert "CITATION_FORMAT" in kb_ingest.citation_id_problem("kb-lowercase-1")
    assert "CLAUSE_ID_PREFIXES" in kb_ingest.citation_id_problem("XYZ-2020-1")
    assert "REF_PATTERN" in kb_ingest.citation_id_problem("PMLA-ABC")


# --------------------------------------------------------------------------- qdrant store over the in-memory backend


def _legacy_reference(monkeypatch: pytest.MonkeyPatch, queries: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Search outputs and citation catalog of the legacy_file store, then switch back to the qdrant store."""
    backend = store.get_backend()
    monkeypatch.delenv(store.STORE_ENV)
    compliance_kb.reset_regulatory_index()
    reference = (_search_snapshot(queries), store.published_category_map())
    monkeypatch.setenv(store.STORE_ENV, "qdrant")
    store.set_backend(backend)
    compliance_kb.reset_regulatory_index()
    return reference


def test_ingest_publishes_legacy_corpus_with_zero_retrieval_drift(
    qdrant_kb: FakeVersionBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    queries = _bench_queries()
    legacy_out, legacy_catalog = _legacy_reference(monkeypatch, queries)

    report = kb_ingest.ingest()
    assert report["status"] == "published" and report["version"] == "compliance_kb__v1"
    assert report["chunks"] == len(_legacy_records()) and report["errors"] == []
    assert set(report["warnings"]) == {
        "category 'memory_policy' is outside the typology categories",
        "category 'prompt_injection' is outside the typology categories",
    }
    assert qdrant_kb.aliases == {"compliance_kb": "compliance_kb__v1"}
    assert [{k: v for k, v in r.items() if k != "_provenance"} for r in store.load_published_records()[1]] == (
        _legacy_records()
    )
    assert _search_snapshot(queries) == legacy_out, "same output, provenance included, from either store"
    assert compliance_kb._sync_search_regulations(SearchRegulationsInput(query="STR deadline")).kb_version == (
        "compliance_kb__v1"
    )
    assert store.published_category_map() == legacy_catalog


def test_reingest_without_changes_is_a_noop_and_every_run_is_audited(
    qdrant_kb: FakeVersionBackend, tmp_path: Path
) -> None:
    first = kb_ingest.ingest()
    second = kb_ingest.ingest()
    assert second["status"] == "unchanged" and second["version"] == first["version"]
    assert qdrant_kb.list_versions("compliance_kb__v") == ["compliance_kb__v1"]
    runs = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["status"] for r in runs] == ["published", "unchanged"]
    assert all(r["operator"] and r["pipeline"] == kb_ingest.PIPELINE_VERSION for r in runs)


def test_embedded_store_bootstraps_on_first_search(qdrant_kb: FakeVersionBackend, tmp_path: Path) -> None:
    assert qdrant_kb.alias_target("compliance_kb") is None
    idx = compliance_kb.require_regulatory_index()
    assert len(idx.clauses) == len(_legacy_records())
    assert qdrant_kb.alias_target("compliance_kb") == "compliance_kb__v1"
    run = json.loads((tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert run["trigger"] == "bootstrap"


@pytest.mark.asyncio
async def test_server_mode_never_bootstraps_and_reports_not_initialised(
    qdrant_kb: FakeVersionBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(store.QDRANT_URL_ENV, "http://qdrant.invalid:6333")
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        compliance_kb._sync_search_regulations(SearchRegulationsInput(query="STR filing deadline"))
    assert err.value.code == "KB_NOT_INITIALISED"
    assert qdrant_kb.collections == {}
    res = await call_mcp_tool("compliance-kb", "search_regulations", {"query": "STR filing deadline"})
    assert res["status"] == "error" and "KB_NOT_INITIALISED" in res["message"]
    assert store.published_category_map() == {}, "the verifier catalog fails closed"


def test_new_version_is_served_after_publish_and_index_reloads(qdrant_kb: FakeVersionBackend, tmp_path: Path) -> None:
    kb_ingest.ingest()
    assert compliance_kb._sync_get_clause("SOP-TEST-001")["error_code"] == "CLAUSE_NOT_FOUND"
    _add_source(tmp_path / "sources", "test_sop.jsonl", [EXTRA])
    report = kb_ingest.ingest()
    assert report["status"] == "published" and report["version"] == "compliance_kb__v2"
    assert report["previous_version"] == "compliance_kb__v1"
    assert compliance_kb._sync_get_clause("SOP-TEST-001")["status"] == "ok"
    assert store.published_category_map()["SOP-TEST-001"] == "governance"
    hits = compliance_kb._sync_search_regulations(
        SearchRegulationsInput(query="quarterly dormant account reactivation review checklist", source_type="internal")
    )
    assert "SOP-TEST-001" in [c.clause_id for c in hits.clauses]


def test_failed_validation_deletes_the_new_version_and_keeps_serving_the_old(
    qdrant_kb: FakeVersionBackend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kb_ingest.ingest()
    _add_source(tmp_path / "sources", "test_sop.jsonl", [EXTRA])
    real_upsert = qdrant_kb.upsert
    monkeypatch.setattr(qdrant_kb, "upsert", lambda name, points: real_upsert(name, points[:-1]))  # lose one point
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        kb_ingest.ingest()
    assert err.value.code == "KB_INDEX_INCONSISTENT"
    assert qdrant_kb.alias_target("compliance_kb") == "compliance_kb__v1"
    assert qdrant_kb.list_versions("compliance_kb__v") == ["compliance_kb__v1"]
    assert compliance_kb._sync_get_clause("SOP-TEST-001")["error_code"] == "CLAUSE_NOT_FOUND"
    last = json.loads((tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["status"] == "failed" and last["error_code"] == "KB_INDEX_INCONSISTENT"


def test_concurrent_publish_is_rejected(qdrant_kb: FakeVersionBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    real_upsert = qdrant_kb.upsert

    def racing_upsert(name: str, points: list[Any]) -> None:
        real_upsert(name, points)
        qdrant_kb.create_version("compliance_kb__other", {"lsa": len(points[0][1]["lsa"])})
        qdrant_kb.aliases["compliance_kb"] = "compliance_kb__other"  # another writer published meanwhile

    monkeypatch.setattr(qdrant_kb, "upsert", racing_upsert)
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        kb_ingest.ingest()
    assert err.value.code == "KB_CONCURRENT_PUBLISH"
    assert qdrant_kb.alias_target("compliance_kb") == "compliance_kb__other"
    assert "compliance_kb__v1" not in qdrant_kb.collections


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("no_sidecar", "MISSING_METADATA"),
        ("bad_id", "INVALID_CHUNK_ID"),
        ("hash", "SOURCE_HASH_MISMATCH"),
        ("format", "UNSUPPORTED_FORMAT"),
        ("dup_id", "DUPLICATE_CHUNK_ID"),
        ("dup_doc", "DUPLICATE_DOC_KEY"),
    ],
)
def test_any_source_error_blocks_publication(
    qdrant_kb: FakeVersionBackend, tmp_path: Path, case: str, code: str
) -> None:
    src = tmp_path / "sources"
    if case == "no_sidecar":
        (src / "orphan.pdf").write_bytes(b"%PDF-1.4\n")
    elif case == "bad_id":
        _add_source(src, "s.jsonl", [{**EXTRA, "passage_id": "XYZ-2020-1"}])
    elif case == "hash":
        _add_source(src, "s.jsonl", [EXTRA], sha256="0" * 64)
    elif case == "format":
        _add_source(src, "s.jsonl", [EXTRA], format="pdf")
    elif case == "dup_id":
        _add_source(src, "s.jsonl", [{**EXTRA, "passage_id": "PMLA-2002-S12-P01"}])
    else:
        _add_source(src, "s.jsonl", [EXTRA], doc_key="LEGACYV2")
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        kb_ingest.ingest()
    assert err.value.code == "KB_SOURCE_ERRORS" and code in str(err.value)
    assert qdrant_kb.alias_target("compliance_kb") is None and qdrant_kb.collections == {}


def test_sidecar_sha256_is_checked_over_lf_normalised_text(qdrant_kb: FakeVersionBackend, tmp_path: Path) -> None:
    import hashlib

    src = tmp_path / "sources"
    _add_source(src, "s.jsonl", [EXTRA])
    data = (src / "s.jsonl").read_bytes()
    (src / "s.jsonl").write_bytes(data.replace(b"\n", b"\r\n"))  # a CRLF checkout of the same text
    meta = json.loads((src / "s.jsonl.meta.yaml").read_text(encoding="utf-8"))
    meta["sha256"] = hashlib.sha256(data).hexdigest()
    (src / "s.jsonl.meta.yaml").write_text(json.dumps(meta), encoding="utf-8")
    assert kb_ingest.ingest()["status"] == "published"


def test_sources_under_eval_or_symlinked_are_refused(tmp_path: Path) -> None:
    with pytest.raises(kb_ingest.SourceError) as err:
        kb_ingest._check_path(Path("eval/retrieval_bench_v2.jsonl"))
    assert err.value.code == "PATH_OUTSIDE_ROOT"
    link = tmp_path / "link.jsonl"
    link.symlink_to(LEGACY.resolve())
    with pytest.raises(kb_ingest.SourceError):
        kb_ingest._check_path(link)


@pytest.mark.asyncio
async def test_vector_store_failure_is_a_tool_error_not_an_abstention(
    qdrant_kb: FakeVersionBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(_alias: str) -> str | None:
        raise OSError("connection refused")

    monkeypatch.setattr(qdrant_kb, "alias_target", down)
    with pytest.raises(KnowledgeBaseUnavailable) as err:
        compliance_kb.require_regulatory_index()
    assert err.value.code == "KB_STORE_UNAVAILABLE"
    res = await call_mcp_tool("compliance-kb", "search_regulations", {"query": "STR filing deadline"})
    assert res["status"] == "error" and "KB_STORE_UNAVAILABLE" in res["message"]
    clause = await call_mcp_tool("compliance-kb", "get_clause_by_id", {"clause_id": "PMLA-2002-S12-P01"})
    assert clause["error_code"] == "KB_STORE_UNAVAILABLE"


def test_validate_published_checks_the_stored_version(qdrant_kb: FakeVersionBackend) -> None:
    kb_ingest.ingest()
    assert kb_ingest.validate_published()["problems"] == []
    name = "compliance_kb__v1"
    pid = next(iter(qdrant_kb.collections[name]))
    vec, payload = qdrant_kb.collections[name][pid]
    qdrant_kb.collections[name][pid] = (vec, {**payload, "content_sha256": "tampered"})
    assert kb_ingest.validate_published()["problems"]


# --------------------------------------------------------------------------- CLI


def test_kb_cli_status_validate_and_ingest_on_the_default_store() -> None:
    runner = CliRunner()
    status = runner.invoke(cli_app, ["kb", "status"])
    assert status.exit_code == 0 and json.loads(status.stdout)["store"] == "legacy_file"
    validate = runner.invoke(cli_app, ["kb", "validate"])
    assert validate.exit_code == 0 and json.loads(validate.stdout)["problems"] == []
    ingest = runner.invoke(cli_app, ["kb", "ingest"])
    assert ingest.exit_code == 1  # ingestion needs the qdrant store


def test_kb_cli_ingest_publishes_with_the_qdrant_store(qdrant_kb: FakeVersionBackend) -> None:
    res = CliRunner().invoke(cli_app, ["kb", "ingest"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["version"] == "compliance_kb__v1"


# --------------------------------------------------------------------------- real qdrant-client (skipped without it)


def test_real_qdrant_embedded_features_spike() -> None:
    """The Qdrant features the store depends on, against the real client in local (embedded, in-memory) mode."""
    qdrant_client = pytest.importorskip("qdrant_client")
    backend = store.QdrantBackend(qdrant_client.QdrantClient(location=":memory:"))
    backend.create_version("kb__v1", {"lsa": 3})
    points = [(kb_ingest.point_id(f"SOP-T-{i}"), {"lsa": [1.0, float(i), 0.5]}, {"ordinal": i}) for i in range(300)]
    backend.upsert("kb__v1", points)
    assert backend.count("kb__v1") == 300
    stored = backend.scroll("kb__v1", with_vectors=True)
    assert len(stored) == 300 and {p[0] for p in stored} == {p[0] for p in points}
    assert len(stored[0][1]["lsa"]) == 3
    assert backend.nearest("kb__v1", "lsa", [1.0, 7.0, 0.5], 1)[0][0] == kb_ingest.point_id("SOP-T-7")
    backend.switch_alias("kb", "kb__v1", None)
    assert backend.alias_target("kb") == "kb__v1"
    backend.create_version("kb__v2", {"lsa": 3})
    backend.switch_alias("kb", "kb__v2", "kb__v1")
    assert backend.alias_target("kb") == "kb__v2"
    backend.delete_version("kb__v1")
    assert backend.list_versions("kb__v") == ["kb__v2"]


def test_real_qdrant_ingest_round_trip_has_zero_drift(
    qdrant_kb: FakeVersionBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    qdrant_client = pytest.importorskip("qdrant_client")
    queries = _bench_queries()[:30]
    store.set_backend(store.QdrantBackend(qdrant_client.QdrantClient(location=":memory:")))
    legacy_out, _ = _legacy_reference(monkeypatch, queries)
    assert kb_ingest.ingest()["status"] == "published"
    assert kb_ingest.validate_published()["problems"] == []
    assert [{k: v for k, v in r.items() if k != "_provenance"} for r in store.load_published_records()[1]] == (
        _legacy_records()
    )
    assert _search_snapshot(queries) == legacy_out
