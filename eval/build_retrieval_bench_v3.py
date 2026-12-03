"""
Retrieval Benchmark v3 toolkit (RAG Phase 7): human-labelled queries over the ingested official documents.

Protocol (docs/preregistration.md, amendment 2026-12-03c):
  1. `template`   writes `eval/retrieval_bench_v3/queries.csv`. A teammate who has not read the corpus and does not
                  tune retrieval writes 60+ analyst questions in it (`query_type`: paraphrase, multi_part,
                  exact_clause or unanswerable).
  2. `candidates` pools the top-`depth` passages of every pipeline for each query and writes one shuffled sheet per
                  annotator (`labels_annotator_1.csv`, `labels_annotator_2.csv`): rank and pipeline are hidden.
  3. Two annotators fill the `relevant` column (1 = the passage answers the question, 0 = it does not) on their
     own sheet, without seeing the other.
  4. `merge`      checks both sheets cover the same pairs, reports Cohen's kappa, and writes
                  `eval/retrieval_bench_v3.jsonl` from the pairs both marked relevant. Disagreements go to
                  `adjudication.csv`; the bench is written only once every disagreement has an `adjudicated` label.
  Then: `python -m src.cli retrieval-bench --report --bench eval/retrieval_bench_v3.jsonl`.

Pooling from the systems under test favours them (a known limit of pooled IR judgments); the depth is recorded.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import random
import sys
from typing import Any

from eval.judge import cohens_kappa

BENCH_DIR = Path("eval/retrieval_bench_v3")
QUERIES = BENCH_DIR / "queries.csv"
ADJUDICATION = BENCH_DIR / "adjudication.csv"
AGREEMENT = BENCH_DIR / "agreement.json"
BENCH_PATH = Path("eval/retrieval_bench_v3.jsonl")
QUERY_FIELDS = ("query_id", "query", "query_type", "author", "notes")
QUERY_TYPES = ("paraphrase", "multi_part", "exact_clause", "unanswerable")
LABEL_FIELDS = ("query_id", "query", "chunk_id", "title", "locator", "text", "relevant")
POOL_MODES = ("bm25_only", "dense_only", "hybrid_rrf", "hybrid_rrf_rerank")
MIN_QUERIES = 60


class BenchError(Exception):
    """The labelling files are incomplete or inconsistent."""


def labels_path(annotator: int, bench_dir: Path = BENCH_DIR) -> Path:
    return bench_dir / f"labels_annotator_{annotator}.csv"


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def _write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_template(path: Path = QUERIES) -> Path:
    """An empty query sheet (refuses to overwrite one that already has queries)."""
    if path.exists() and _read_csv(path):
        raise BenchError(f"{path} already has queries; not overwriting")
    _write_csv(path, QUERY_FIELDS, [])
    return path


def load_queries(path: Path = QUERIES, *, min_queries: int = MIN_QUERIES) -> list[dict[str, str]]:
    rows = [r for r in _read_csv(path) if r.get("query")]
    ids = [r["query_id"] for r in rows]
    problems = [f"duplicate query_id {q}" for q in sorted({q for q in ids if ids.count(q) > 1})]
    problems += [
        f"{r['query_id'] or '?'}: query_type must be one of {QUERY_TYPES}"
        for r in rows
        if r["query_type"] not in QUERY_TYPES
    ]
    problems += [f"row without query_id: {r['query'][:40]!r}" for r in rows if not r["query_id"]]
    if len(rows) < min_queries:
        problems.append(f"{len(rows)} queries; the protocol needs at least {min_queries}")
    if problems:
        raise BenchError("; ".join(problems))
    return rows


def pool(query: str, depth: int) -> list[Any]:
    """Union of every pipeline's top-`depth` passages for `query`, first-seen order (clauses with provenance)."""
    from src.mcp_servers.compliance_kb import SearchRegulationsInput, _sync_search_regulations

    seen: dict[str, Any] = {}
    for mode in POOL_MODES:
        out = _sync_search_regulations(SearchRegulationsInput(query=query, mode=mode, top_k=depth))
        for clause in out.clauses:
            seen.setdefault(clause.clause_id, clause)
    return list(seen.values())


def write_candidates(
    depth: int = 10, *, bench_dir: Path = BENCH_DIR, min_queries: int = MIN_QUERIES
) -> dict[str, Any]:
    """One shuffled sheet per annotator over the same pooled (query, passage) pairs."""
    queries = load_queries(bench_dir / QUERIES.name, min_queries=min_queries)
    for annotator in (1, 2):
        existing = labels_path(annotator, bench_dir)
        if existing.exists() and any(r.get("relevant") for r in _read_csv(existing)):
            raise BenchError(f"{existing} already has labels; not overwriting")
    rows = []
    for q in queries:
        for clause in pool(q["query"], depth):
            rows.append(
                {
                    "query_id": q["query_id"],
                    "query": q["query"],
                    "chunk_id": clause.clause_id,
                    "title": clause.title,
                    "locator": clause.locator,
                    "text": clause.text,
                    "relevant": "",
                }
            )
    for annotator in (1, 2):
        sheet = list(rows)
        random.Random(annotator).shuffle(sheet)  # noqa: S311 - presentation order only, not security
        _write_csv(labels_path(annotator, bench_dir), LABEL_FIELDS, sheet)
    return {"queries": len(queries), "pairs": len(rows), "depth": depth, "pipelines": list(POOL_MODES)}


def _labels(path: Path) -> dict[tuple[str, str], str]:
    rows = _read_csv(path)
    bad = [f"{r['query_id']}/{r['chunk_id']}" for r in rows if r.get("relevant") not in ("0", "1")]
    if bad:
        raise BenchError(f"{path.name}: {len(bad)} pair(s) without a 0/1 label, e.g. {bad[:3]}")
    return {(r["query_id"], r["chunk_id"]): r["relevant"] for r in rows}


def merge(
    *, bench_dir: Path = BENCH_DIR, bench_path: Path = BENCH_PATH, min_queries: int = MIN_QUERIES
) -> dict[str, Any]:
    """Agreement report, adjudication sheet for disagreements, and the bench once every disagreement is resolved."""
    queries = load_queries(bench_dir / QUERIES.name, min_queries=min_queries)
    first, second = _labels(labels_path(1, bench_dir)), _labels(labels_path(2, bench_dir))
    if set(first) != set(second):
        raise BenchError(f"the two sheets cover different pairs ({len(set(first) ^ set(second))} differ)")
    pairs = sorted(first)
    kappa = cohens_kappa([first[p] for p in pairs], [second[p] for p in pairs])
    disagreements = [p for p in pairs if first[p] != second[p]]
    adjudicated = {}
    adjudication_file = bench_dir / ADJUDICATION.name
    if adjudication_file.exists():
        adjudicated = {(r["query_id"], r["chunk_id"]): r["adjudicated"] for r in _read_csv(adjudication_file)}
    unresolved = [p for p in disagreements if adjudicated.get(p) not in ("0", "1")]
    report = {
        "queries": len(queries),
        "pairs": len(pairs),
        "cohens_kappa": round(kappa, 4),
        "disagreements": len(disagreements),
        "unresolved": len(unresolved),
    }
    (bench_dir / AGREEMENT.name).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if unresolved:
        _write_csv(
            adjudication_file,
            ("query_id", "chunk_id", "annotator_1", "annotator_2", "adjudicated"),
            [
                {
                    "query_id": q,
                    "chunk_id": c,
                    "annotator_1": first[(q, c)],
                    "annotator_2": second[(q, c)],
                    "adjudicated": adjudicated.get((q, c), ""),
                }
                for q, c in disagreements
            ],
        )
        return {**report, "bench_written": False, "next": f"fill the adjudicated column of {adjudication_file}"}

    def final(pair: tuple[str, str]) -> str:
        return first[pair] if first[pair] == second[pair] else adjudicated[pair]

    with bench_path.open("w", encoding="utf-8") as fh:
        for q in queries:
            relevant = sorted(c for (qid, c) in pairs if qid == q["query_id"] and final((qid, c)) == "1")
            fh.write(
                json.dumps(
                    {
                        "query_id": q["query_id"],
                        "query": q["query"],
                        "query_type": q["query_type"],
                        "expected_ids": relevant,
                        "unanswerable": not relevant,
                    }
                )
                + "\n"
            )
    return {**report, "bench_written": True, "bench": str(bench_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retrieval Benchmark v3 labelling toolkit")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("template", help="write an empty queries.csv")
    cand = sub.add_parser("candidates", help="pooled, shuffled labelling sheets for two annotators")
    cand.add_argument("--depth", type=int, default=10)
    sub.add_parser("merge", help="agreement, adjudication sheet, and the bench JSONL")
    args = parser.parse_args(argv)
    try:
        if args.command == "template":
            result: Any = {"written": str(write_template())}
        elif args.command == "candidates":
            result = write_candidates(args.depth)
        else:
            result = merge()
    except BenchError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
