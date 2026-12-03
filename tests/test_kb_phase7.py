"""
RAG Phase 7 — official-source sidecars, pending sources, the table-parsing switch and the benchmark v3 toolkit.
"""

from __future__ import annotations

import csv
from collections.abc import Iterator
import json
from pathlib import Path
import shutil

import pytest

from eval import build_retrieval_bench_v3 as bench3
from eval.retrieval_eval import run_retrieval_benchmark
from src.knowledge import ingest as kb_ingest
from src.knowledge import store
from src.knowledge.chunking import chunk_blocks
from src.knowledge.extract import EXTENSIONS, Block
from src.mcp_servers import compliance_kb
from tests.fakes import FakeVersionBackend

SOURCES = Path("data/knowledge/sources")
OFFICIAL = sorted(p for p in SOURCES.glob("*.meta.yaml"))


def test_every_official_sidecar_is_valid_and_matches_its_file_name() -> None:
    assert len(OFFICIAL) == 7
    for sidecar in OFFICIAL:
        document = sidecar.with_name(sidecar.name[: -len(".meta.yaml")])
        meta = kb_ingest.load_sidecar(document)  # doc_key, categories and patterns are validated here
        assert EXTENSIONS[document.suffix] == meta.format, sidecar.name
        assert meta.source_type == "regulatory" and meta.source_url.startswith("https://")
        assert not meta.sha256 and not meta.retrieved_on, "filled in by whoever downloads the file"


def test_sidecars_without_their_document_are_pending_and_do_not_block_ingestion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert set(store.pending_sources()) == {p.name[: -len(".meta.yaml")] for p in OFFICIAL}
    monkeypatch.setenv(store.STORE_ENV, "qdrant")
    monkeypatch.setattr(store, "audit_log_path", lambda: tmp_path / "runs.jsonl")
    store.set_backend(FakeVersionBackend())
    compliance_kb.reset_regulatory_index()
    try:
        report = kb_ingest.ingest()
        assert report["status"] == "published" and report["errors"] == []
        assert [d["doc_key"] for d in report["documents"]] == ["LEGACYV2"]
        assert len(store.status()["pending_sources"]) == 7
    finally:
        store.set_backend(None)
        compliance_kb.reset_regulatory_index()


@pytest.fixture
def kb_tmp_sources(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    monkeypatch.setenv(store.STORE_ENV, "qdrant")
    sources = tmp_path / "sources"
    sources.mkdir()
    cfg = store.kb_policy().model_copy(update={"source_dirs": [str(sources)]})
    monkeypatch.setattr(store, "kb_policy", lambda: cfg)
    monkeypatch.setattr(store, "audit_log_path", lambda: tmp_path / "runs.jsonl")
    store.set_backend(FakeVersionBackend())
    compliance_kb.reset_regulatory_index()
    yield sources
    store.set_backend(None)
    monkeypatch.undo()
    compliance_kb.reset_regulatory_index()


def test_a_downloaded_document_ingests_with_its_committed_sidecar(kb_tmp_sources: Path) -> None:
    name = "rbi_kyc_master_direction_2016.html"
    shutil.copy(SOURCES / f"{name}.meta.yaml", kb_tmp_sources / f"{name}.meta.yaml")
    (kb_tmp_sources / name).write_text(
        "<h1>Chapter VI Periodic Updation</h1><p>38. Periodic updation shall be carried out at least once in every "
        "two years for high risk customers.</p><h1>Chapter IX Politically Exposed Persons</h1><p>41. Banks shall "
        "obtain senior management approval for establishing a relationship with a PEP.</p>",
        encoding="utf-8",
    )
    report = kb_ingest.ingest()
    assert report["status"] == "published"
    assert compliance_kb._sync_get_clause("KB-RBIKYCMD2016-P38-01")["category"] == "periodic_updation"
    assert compliance_kb._sync_get_clause("KB-RBIKYCMD2016-P41-01")["category"] == "pep"
    assert store.pending_sources() == []


def test_table_mode_text_treats_rows_as_paragraphs() -> None:
    rows = [Block("row", f"Customer {i} | High | 2 years", f"row {i}", header=("Name", "Risk", "Interval")) for i in range(4)]
    table = chunk_blocks(rows, target=300, max_words=350, min_words=1)
    plain = chunk_blocks(rows, target=300, max_words=350, min_words=1, tables="text")
    assert [c.kind for c in table] == ["table"] and table[0].text.startswith("Columns: Name | Risk | Interval")
    assert all(c.kind == "text" and "Columns:" not in c.text for c in plain)


# --------------------------------------------------------------------------- benchmark v3 toolkit


def _write_queries(bench_dir: Path) -> None:
    rows = [
        {"query_id": "V3-001", "query": "When must a suspicious transaction report reach FIU-IND?", "query_type": "paraphrase"},
        {"query_id": "V3-002", "query": "Rule 3 PMLR", "query_type": "exact_clause"},
        {"query_id": "V3-003", "query": "How do I bake a chocolate cake?", "query_type": "unanswerable"},
    ]
    with (bench_dir / "queries.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=bench3.QUERY_FIELDS)
        writer.writeheader()
        writer.writerows([{**r, "author": "tester", "notes": ""} for r in rows])


def _label(bench_dir: Path, annotator: int, rule: object) -> None:
    path = bench3.labels_path(annotator, bench_dir)
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for row in rows:
        row["relevant"] = rule(row)  # type: ignore[operator]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=bench3.LABEL_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_bench_v3_toolkit_end_to_end(tmp_path: Path) -> None:
    bench_dir = tmp_path / "v3"
    bench3.write_template(bench_dir / "queries.csv")
    _write_queries(bench_dir)
    with pytest.raises(bench3.BenchError):
        bench3.write_template(bench_dir / "queries.csv")  # never overwrites queries
    summary = bench3.write_candidates(3, bench_dir=bench_dir, min_queries=3)
    assert summary["queries"] == 3 and summary["pairs"] > 0
    one = list(csv.DictReader(bench3.labels_path(1, bench_dir).open(encoding="utf-8")))
    two = list(csv.DictReader(bench3.labels_path(2, bench_dir).open(encoding="utf-8")))
    assert {(r["query_id"], r["chunk_id"]) for r in one} == {(r["query_id"], r["chunk_id"]) for r in two}
    assert [r["chunk_id"] for r in one] != [r["chunk_id"] for r in two], "each annotator sees a different order"
    assert not any(r["query_id"] == "V3-003" for r in one), "an abstaining query adds no candidates"

    with pytest.raises(bench3.BenchError):
        bench3.merge(bench_dir=bench_dir, bench_path=tmp_path / "b.jsonl", min_queries=3)  # labels missing

    def strict(row: dict[str, str]) -> str:
        return "1" if row["chunk_id"].startswith(("PMLR-2005-R8", "PMLR-2005-R3")) else "0"

    def lenient(row: dict[str, str]) -> str:
        return "1" if row["chunk_id"].startswith(("PMLR-2005-R8", "PMLR-2005-R3", "PMLA-2002-S12")) else "0"

    _label(bench_dir, 1, strict)
    _label(bench_dir, 2, lenient)
    first = bench3.merge(bench_dir=bench_dir, bench_path=tmp_path / "b.jsonl", min_queries=3)
    if first["disagreements"]:
        assert first["bench_written"] is False and (bench_dir / "adjudication.csv").exists()
        _label_adjudication(bench_dir)
    final = bench3.merge(bench_dir=bench_dir, bench_path=tmp_path / "b.jsonl", min_queries=3)
    assert final["bench_written"] is True and -1.0 <= final["cohens_kappa"] <= 1.0
    lines = [json.loads(line) for line in (tmp_path / "b.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [q["query_id"] for q in lines] == ["V3-001", "V3-002", "V3-003"]
    assert lines[2]["unanswerable"] is True and lines[2]["expected_ids"] == []
    assert lines[1]["expected_ids"] and all(c.startswith("PMLR-2005-R3") for c in lines[1]["expected_ids"])
    assert all(q["unanswerable"] == (not q["expected_ids"]) for q in lines)
    result = run_retrieval_benchmark(tmp_path / "b.jsonl")
    assert result["total_queries"] == 3 and result["n_unanswerable"] == sum(q["unanswerable"] for q in lines)


def _label_adjudication(bench_dir: Path) -> None:
    path = bench_dir / "adjudication.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    for row in rows:
        row["adjudicated"] = row["annotator_1"]  # the stricter annotator wins in this test
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def test_bench_v3_rejects_bad_query_sheets(tmp_path: Path) -> None:
    bench_dir = tmp_path / "v3"
    bench_dir.mkdir()
    (bench_dir / "queries.csv").write_text(
        "query_id,query,query_type,author,notes\nQ1,a question,opinion,x,\nQ1,another,paraphrase,x,\n", encoding="utf-8"
    )
    with pytest.raises(bench3.BenchError) as err:
        bench3.load_queries(bench_dir / "queries.csv")
    message = str(err.value)
    assert "duplicate query_id Q1" in message and "query_type" in message and "at least 60" in message
