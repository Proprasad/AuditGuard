"""
Retrieval v2 Benchmark Evaluator (`eval/retrieval_eval.py`).

Evaluates all 4 pipelines (`bm25_only`, `dense_only`, `hybrid_rrf`, `hybrid_rrf_rerank`)
on `eval/retrieval_bench_v2.jsonl` (>= 100 queries with 20% unanswerable) and computes, over answerable queries:
  - Hit@1, Hit@3, Hit@5: share of queries with at least one relevant passage in the top k
  - Recall@1, Recall@3, Recall@5: standard recall, |relevant ∩ top k| / |relevant| (no per-k capping)
  - MRR (top 5) and nDCG@5
  - Abstain Precision, Abstain Recall, Abstain F1 (on unanswerable vs answerable queries)
  - per-query latency p50 / p95 in milliseconds (machine-dependent)
  - paired bootstrap 95% CIs of Hit@1, Recall@5 and nDCG@5 differences for every pipeline pair

Before Phase 1 (2026-12-03) the column named "Recall@1" held Hit@1 (`|E∩top1| / min(1, |E|)`). That value is now
reported as `hit_at_1`, and `recall_at_1` is standard recall. Recall@3 and Recall@5 are numerically unchanged on this
benchmark because no query has more than 3 relevant passages.
"""

from __future__ import annotations

import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import time
from typing import Any

from eval.stats import paired_cluster_bootstrap_diff, percentile
from src.mcp_servers.compliance_kb import (
    DEFAULT_RETRIEVAL_MODE,
    RetrievalMode,
    SearchRegulationsInput,
    _sync_search_regulations,
    active_backend,
)

BENCH_V2_PATH = Path("eval/retrieval_bench_v2.jsonl")
ALL_PIPELINES: tuple[RetrievalMode, ...] = (
    "bm25_only",
    "dense_only",
    "hybrid_rrf",
    "hybrid_rrf_rerank",
)
CUTOFFS = (1, 3, 5)
# Metrics compared pairwise between pipelines (per-query values, paired by query).
PAIRED_METRICS = ("hit_at_1", "recall_at_5", "ndcg_at_5")
BOOTSTRAP_SEED = 1234
BOOTSTRAP_RESAMPLES = 2000

METRIC_DEFINITIONS = {
    "hit_at_k": "share of answerable queries with >= 1 relevant passage in the top k",
    "recall_at_k": "mean over answerable queries of |relevant ∩ top k| / |relevant|",
    "mrr": "mean reciprocal rank of the first relevant passage within the top 5",
    "ndcg_at_5": "binary-relevance nDCG over the top 5",
    "latency_ms": "wall-clock time of one search_regulations call in process (machine-dependent)",
    "abstained_answerable": "an answerable query that abstained scores 0 on every ranking metric",
}


def _dcg_at_k(returned: list[str], relevant: set[str], k: int = 5) -> float:
    return sum(
        1.0 / math.log2(rank + 1)
        for rank, cid in enumerate(returned[:k], start=1)
        if cid in relevant
    )


def _ndcg_at_k(returned: list[str], relevant: set[str], k: int = 5) -> float:
    n_rel = min(len(relevant), k)
    if n_rel == 0:
        return 0.0
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, n_rel + 1))
    return _dcg_at_k(returned, relevant, k=k) / idcg


def score_query(returned: list[str], expected: set[str]) -> dict[str, float]:
    """Ranking metrics of one answerable query (`expected` must be non-empty)."""
    scores: dict[str, float] = {}
    for k in CUTOFFS:
        found = len(expected & set(returned[:k]))
        scores[f"hit_at_{k}"] = 1.0 if found else 0.0
        scores[f"recall_at_{k}"] = found / len(expected)
    scores["mrr"] = next((1.0 / rank for rank, cid in enumerate(returned[:5], start=1) if cid in expected), 0.0)
    scores["ndcg_at_5"] = _ndcg_at_k(returned, expected, k=5)
    return scores


def _evaluate_pipeline_detailed(
    queries: list[dict[str, Any]],
    mode: RetrievalMode,
    *,
    decompose: bool = True,
) -> tuple[dict[str, Any], dict[str, list[float]]]:
    """Run one pipeline; return (aggregate metrics, per-answerable-query metric vectors in query order)."""
    per_query: dict[str, list[float]] = {}
    latencies: list[float] = []
    tp_abstain = fp_abstain = fn_abstain = tn_abstain = 0

    for q in queries:
        started = time.perf_counter()
        out = _sync_search_regulations(
            SearchRegulationsInput(query=str(q["query"]), top_k=5, decompose=decompose, mode=mode)
        )
        latencies.append((time.perf_counter() - started) * 1000.0)
        returned = [c.clause_id for c in out.clauses]
        expected = {str(cid) for cid in q.get("expected_ids", [])}
        unanswerable = bool(q.get("unanswerable", len(expected) == 0))
        abstained = bool(out.abstained or len(returned) == 0)

        if unanswerable:
            if abstained:
                tp_abstain += 1
            else:
                fn_abstain += 1
            continue
        if abstained:
            fp_abstain += 1
        else:
            tn_abstain += 1
        for key, value in score_query([] if abstained else returned, expected).items():
            per_query.setdefault(key, []).append(value)

    n_ans = fp_abstain + tn_abstain
    denom = max(n_ans, 1)
    abstain_prec = tp_abstain / (tp_abstain + fp_abstain) if (tp_abstain + fp_abstain) > 0 else 0.0
    abstain_rec = tp_abstain / (tp_abstain + fn_abstain) if (tp_abstain + fn_abstain) > 0 else 0.0
    abstain_f1 = (
        (2.0 * abstain_prec * abstain_rec / (abstain_prec + abstain_rec))
        if (abstain_prec + abstain_rec) > 0
        else 0.0
    )
    metrics: dict[str, Any] = {
        "mode": mode,
        "n_answerable": n_ans,
        "n_unanswerable": tp_abstain + fn_abstain,
        **{key: round(sum(vals) / denom, 4) for key, vals in sorted(per_query.items())},
        "abstain_precision": round(abstain_prec, 4),
        "abstain_recall": round(abstain_rec, 4),
        "abstain_f1": round(abstain_f1, 4),
        "latency_ms_p50": round(percentile(latencies, 50), 3) if latencies else 0.0,
        "latency_ms_p95": round(percentile(latencies, 95), 3) if latencies else 0.0,
        "tp_abstain": tp_abstain,
        "fp_abstain": fp_abstain,
        "fn_abstain": fn_abstain,
        "tn_abstain": tn_abstain,
    }
    return metrics, per_query


def evaluate_pipeline(
    queries: list[dict[str, Any]],
    mode: RetrievalMode,
    *,
    decompose: bool = True,
) -> dict[str, Any]:
    """Run one retrieval pipeline across all benchmark queries and compute IR + abstention metrics."""
    metrics, _ = _evaluate_pipeline_detailed(queries, mode, decompose=decompose)
    return metrics


def paired_comparisons(per_query: dict[str, dict[str, list[float]]]) -> list[dict[str, Any]]:
    """Paired bootstrap 95% CI of `a - b` for every pipeline pair and every metric in `PAIRED_METRICS`."""
    rows: list[dict[str, Any]] = []
    for mode_a, mode_b in combinations(ALL_PIPELINES, 2):
        for metric in PAIRED_METRICS:
            vals_a, vals_b = per_query[mode_a].get(metric, []), per_query[mode_b].get(metric, [])
            if not vals_a or len(vals_a) != len(vals_b):
                continue
            res = paired_cluster_bootstrap_diff(vals_a, vals_b, n_boot=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED)
            rows.append(
                {
                    "a": mode_a,
                    "b": mode_b,
                    "metric": metric,
                    "diff_a_minus_b": round(res["diff_a_minus_b"], 4),
                    "ci_low": round(res["ci_low"], 4),
                    "ci_high": round(res["ci_high"], 4),
                    "ci_excludes_zero": res["ci_excludes_zero"],
                }
            )
    return rows


def split_queries(queries: list[dict[str, Any]], part: str) -> list[dict[str, Any]]:
    """The frozen half-split (docs/preregistration.md, 2026-12-03): `tune` / `test` by SHA-256 of `query_id`.

    It depends only on the query IDs, so it never changes with the retrieval code. `all` returns every query.
    """
    if part == "all":
        return list(queries)
    if part not in ("tune", "test"):
        raise ValueError(f"split must be all, tune or test, not {part!r}")
    want = 0 if part == "tune" else 1
    return [q for q in queries if int(hashlib.sha256(str(q["query_id"]).encode()).hexdigest(), 16) % 2 == want]


def run_retrieval_benchmark(bench_path: Path = BENCH_V2_PATH, *, split: str = "all") -> dict[str, Any]:
    """Evaluate all 4 pipelines on `bench_path` (optionally one half of it) and identify the empirical best mode."""
    all_queries = [json.loads(ln) for ln in bench_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    queries = split_queries(all_queries, split)
    results: dict[str, dict[str, Any]] = {}
    per_query: dict[str, dict[str, list[float]]] = {}
    for mode in ALL_PIPELINES:
        results[mode], per_query[mode] = _evaluate_pipeline_detailed(queries, mode)
    best_mode = max(
        ALL_PIPELINES,
        key=lambda m: (
            results[m]["hit_at_1"],
            results[m]["ndcg_at_5"],
            results[m]["mrr"],
            results[m]["abstain_f1"],
        ),
    )
    bm25_h1 = results["bm25_only"]["hit_at_1"]
    default_h1 = results[DEFAULT_RETRIEVAL_MODE]["hit_at_1"]
    return {
        "benchmark_path": str(bench_path),
        "total_queries": len(queries),
        "n_answerable": sum(1 for q in queries if not q.get("unanswerable", False)),
        "n_unanswerable": sum(1 for q in queries if q.get("unanswerable", False)),
        "backend": active_backend(),
        **({"split": split} if split != "all" else {}),
        "default_mode": DEFAULT_RETRIEVAL_MODE,
        "empirical_best_mode": best_mode,
        "default_beats_or_ties_bm25_r1": default_h1 >= bm25_h1,
        "metric_definitions": METRIC_DEFINITIONS,
        "bootstrap": {"seed": BOOTSTRAP_SEED, "resamples": BOOTSTRAP_RESAMPLES, "unit": "query"},
        "paired_comparisons": paired_comparisons(per_query),
        "results": results,
    }


def compare_backends(
    bench_path: Path = BENCH_V2_PATH, *, split: str = "test", mode: RetrievalMode = DEFAULT_RETRIEVAL_MODE
) -> dict[str, Any]:
    """Neural vs builtin on the same queries, with the decision rule of docs/preregistration.md (2026-12-03)."""
    from src.mcp_servers import neural_retrieval

    queries = split_queries(
        [json.loads(ln) for ln in bench_path.read_text(encoding="utf-8").splitlines() if ln.strip()], split
    )
    previous = neural_retrieval._BACKEND_OVERRIDE
    runs: dict[str, tuple[dict[str, Any], dict[str, list[float]]]] = {}
    try:
        for backend in ("builtin", "neural"):
            neural_retrieval.set_backend_override(backend)
            runs[backend] = _evaluate_pipeline_detailed(queries, mode)
    finally:
        neural_retrieval.set_backend_override(previous)
    (builtin, b_vec), (neural, n_vec) = runs["builtin"], runs["neural"]
    paired = {}
    for metric in ("hit_at_1", "recall_at_5"):
        res = paired_cluster_bootstrap_diff(
            n_vec[metric], b_vec[metric], n_boot=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED
        )
        paired[metric] = {k: round(res[k], 4) for k in ("diff_a_minus_b", "ci_low", "ci_high")}
    not_worse = all(p["ci_high"] >= 0.0 and p["ci_low"] > -0.05 for p in paired.values())
    adopt = not_worse and neural["abstain_f1"] >= builtin["abstain_f1"]
    return {
        "benchmark_path": str(bench_path),
        "split": split,
        "mode": mode,
        "n_queries": len(queries),
        "builtin": builtin,
        "neural": neural,
        "neural_minus_builtin": paired,
        "decision": "adopt_neural" if adopt else "keep_builtin",
    }


RESULTS_HEADER = (
    "| Pipeline | Hit@1 | Recall@1 | Recall@3 | Recall@5 | Hit@5 | MRR | nDCG@5 | "
    "Abstain Prec | Abstain Rec | Abstain F1 | p50 ms | p95 ms |"
)
RESULTS_RULE = "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"


def results_row(mode: str, m: dict[str, Any], tag: str = "") -> str:
    """One Markdown table row of pipeline metrics (shared by the CLI report and `eval/report.py`)."""
    return (
        f"| `{mode}`{tag} | {float(m['hit_at_1']):.3f} | {float(m['recall_at_1']):.3f} | "
        f"{float(m['recall_at_3']):.3f} | {float(m['recall_at_5']):.3f} | {float(m['hit_at_5']):.3f} | "
        f"{float(m['mrr']):.3f} | {float(m['ndcg_at_5']):.3f} | {float(m['abstain_precision']):.3f} | "
        f"{float(m['abstain_recall']):.3f} | {float(m['abstain_f1']):.3f} | "
        f"{float(m['latency_ms_p50']):.2f} | {float(m['latency_ms_p95']):.2f} |"
    )


def paired_comparison_lines(rows: list[dict[str, Any]]) -> list[str]:
    """Markdown table of the paired bootstrap comparisons."""
    lines = [
        "| A | B | Metric | A − B | 95% CI | CI excludes 0 |",
        "|---|---|---|---:|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['a']}` | `{r['b']}` | {r['metric']} | {float(r['diff_a_minus_b']):+.4f} | "
            f"[{float(r['ci_low']):+.4f}, {float(r['ci_high']):+.4f}] | {'yes' if r['ci_excludes_zero'] else 'no'} |"
        )
    return lines


def format_retrieval_report(summary: dict[str, Any]) -> str:
    """Format a Markdown comparison table across all 4 pipelines."""
    lines = [
        f"# Retrieval v2 Benchmark Report (`{summary['benchmark_path']}`)",
        "",
        f"- **Queries:** `{summary['total_queries']}` "
        f"(`{summary['n_answerable']}` answerable, `{summary['n_unanswerable']}` unanswerable = "
        f"`{summary['n_unanswerable'] / max(summary['total_queries'], 1):.1%}`)",
        f"- **Retrieval backend:** `{summary['backend']}`",
        f"- **Configured Default Mode:** `{summary['default_mode']}`",
        f"- **Empirical Best Mode (Hit@1 -> nDCG@5 -> MRR):** `{summary['empirical_best_mode']}`",
        f"- **Default >= BM25 on Hit@1:** `{summary['default_beats_or_ties_bm25_r1']}`",
        "",
        RESULTS_HEADER,
        RESULTS_RULE,
    ]
    for mode in ALL_PIPELINES:
        tag = " **(default)**" if mode == summary["default_mode"] else ""
        lines.append(results_row(mode, summary["results"][mode], tag))
    lines += ["", "Paired bootstrap 95% CIs (unit: query):", ""]
    lines += paired_comparison_lines(summary["paired_comparisons"])
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    rep = run_retrieval_benchmark()
    print(format_retrieval_report(rep))
