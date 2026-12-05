"""
Retrieval experiment harness (RAG review Wave 1, docs/audit/RAG_REVIEW.md).

One YAML file per arm (`config/experiments/retrieval/*.yaml`):

    id: R2-bge-small-hybrid
    group: R2
    base: wave1                 # current (default) | wave1 (settings shipped before the Wave 2 defaults)
    description: bge-small-en-v1.5 bi-encoder inside hybrid RRF
    mode: hybrid_rrf            # bm25_only | dense_only | hybrid_rrf | hybrid_rrf_rerank
    decompose: true
    top_k: 5
    retrieval:                  # deep-merged onto config/models.yaml -> retrieval, then validated
      dense_encoder: BAAI/bge-small-en-v1.5

Every arm runs on the same corpus and the 110-query benchmark with the frozen tune/test split
(`eval/retrieval_bench_v2_split.json`). Metrics per split: Recall@1/3/5, Precision@5 (= context precision@5), MAP@5,
MRR, nDCG@5, context recall@5, abstention P/R/F1, latency p50/p95 after warm-up, model load time and peak RSS.
Paired bootstrap 95% CIs (10k resamples) compare an arm with a baseline arm per query.
"""

from __future__ import annotations

import json
import math
import resource
import time
from pathlib import Path
from typing import Any, Optional

import numpy as np
import yaml

from src.config import get_policy
from src.core.policy import RetrievalPolicy
from src.mcp_servers import compliance_kb as kb
from src.mcp_servers.retrieval_text import set_retrieval_override

BENCH_PATH = Path("eval/retrieval_bench_v2.jsonl")
SPLIT_PATH = Path("eval/retrieval_bench_v2_split.json")
K = 5
METRICS = ("r1", "r3", "r5", "p5", "map5", "mrr", "ndcg5", "ctx_recall")
CI_METRICS = ("r5", "ndcg5", "mrr")
WARMUP_QUERY = "suspicious transaction report for structured cash deposits"


def load_queries(path: Path = BENCH_PATH) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def load_labelled(path: Path) -> list[dict[str, Any]]:
    """A hand-labelled benchmark (e.g. the compound-query set). Unlabelled rows would count as unanswerable, so they
    are refused: run `python -m src.cli labels retrieval <file> --annotator NAME` first."""
    rows = load_queries(path)
    missing = [str(r["query_id"]) for r in rows if r.get("needs_human_labels") or "expected_ids" not in r]
    if missing or not rows:
        raise ValueError(f"{path}: {len(missing)} of {len(rows)} queries have no human labels yet")
    return rows


def load_split() -> dict[str, set[str]]:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    tune, test = set(split["tune"]), set(split["test"])
    return {"tune": tune, "test": test, "all": tune | test}


# Retrieval settings shipped before the Wave 2 defaults (2026-12-04). Wave 1 arms (`base: wave1`) merge onto these.
# Their recorded results used the LSA dense arm, removed on 2026-12-05: re-running them now measures MiniLM instead.
WAVE1_BASE: dict[str, Any] = {
    "reranker": "weighted",
    "rerank_shortlist": 15,
    "abstention_signal": "builtin",
    "reranker_abstain_min": "0",
    "keep_short_number_tokens": False,
    "vector_store": "numpy",
}


def load_arm(path: Path) -> dict[str, Any]:
    arm = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    arm.setdefault("id", path.stem)
    arm.setdefault("mode", kb.DEFAULT_RETRIEVAL_MODE)
    arm.setdefault("decompose", True)
    arm.setdefault("top_k", K)
    arm.setdefault("retrieval", {})
    arm.setdefault("base", "current")
    if arm["base"] not in ("current", "wave1"):
        raise ValueError(f"{path}: base must be 'current' or 'wave1'")
    arm["config_path"] = str(path)
    return arm


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def arm_policy(overrides: dict[str, Any], base: str = "current") -> RetrievalPolicy:
    """`config/models.yaml -> retrieval` (or its pre-Wave-2 values for `base: wave1`) with `overrides` deep-merged."""
    merged = get_policy().retrieval.model_dump(mode="json")
    if base == "wave1":
        merged = _deep_merge(merged, WAVE1_BASE)
    return RetrievalPolicy.model_validate(_deep_merge(merged, overrides))


def _query_metrics(ret: list[str], exp: set[str]) -> dict[str, float]:
    hits = [1 if c in exp else 0 for c in ret[:K]]
    dcg = sum(1 / math.log2(i + 2) for i, h in enumerate(hits) if h)
    idcg = sum(1 / math.log2(i + 2) for i in range(min(len(exp), K)))
    ap, seen = 0.0, 0
    for i, h in enumerate(hits):
        if h:
            seen += 1
            ap += seen / (i + 1)
    return {
        "r1": float(bool(exp & set(ret[:1]))),
        "r3": len(exp & set(ret[:3])) / min(3, len(exp)),
        "r5": len(exp & set(ret[:5])) / min(5, len(exp)),
        "p5": sum(hits) / K,
        "map5": ap / min(len(exp), K),
        "mrr": next((1 / (i + 1) for i, h in enumerate(hits) if h), 0.0),
        "ndcg5": dcg / idcg,
        "ctx_recall": len(exp & set(ret[:5])) / len(exp),
    }


def _query_llm_variants(arm: dict[str, Any], queries: list[dict[str, Any]]) -> Optional[dict[str, list[str]]]:
    """R5 arms (`query_llm: {arm: hyde|multi_query|step_back, cassette: ...}`): replayed LLM retrieval inputs."""
    spec = arm.get("query_llm")
    if not spec:
        return None
    from eval.retrieval_query_llm import load_all_variants

    return load_all_variants("replay", str(spec["cassette"]), [str(q["query"]) for q in queries])[str(spec["arm"])]


def _search_one(
    arm: dict[str, Any], q: dict[str, Any], variants: Optional[dict[str, list[str]]]
) -> tuple[list[str], list[float], bool]:
    if variants is not None:
        from eval.retrieval_query_llm import fused_search

        return fused_search(str(q["query"]), variants.get(str(q["query"]), []), top_k=arm["top_k"], mode=arm["mode"])
    res = kb._sync_search_regulations(
        kb.SearchRegulationsInput(query=str(q["query"]), top_k=arm["top_k"], decompose=arm["decompose"],
                                  mode=arm["mode"])
    )
    return [c.clause_id for c in res.clauses], [c.relevance_score for c in res.clauses], bool(res.abstained)


def run_arm(arm: dict[str, Any], queries: list[dict[str, Any]]) -> dict[str, Any]:
    """Run one arm over every benchmark query; returns per-query rows plus load/latency/memory facts."""
    set_retrieval_override(arm_policy(arm["retrieval"], arm.get("base", "current")))
    try:
        t0 = time.perf_counter()
        kb._sync_search_regulations(
            kb.SearchRegulationsInput(query=WARMUP_QUERY, top_k=arm["top_k"], mode=arm["mode"])
        )
        load_s = time.perf_counter() - t0  # index build + model load + first query
        rows: dict[str, dict[str, Any]] = {}
        variants = _query_llm_variants(arm, queries)
        for q in queries:
            t1 = time.perf_counter()
            ret, scores, abstained = _search_one(arm, q, variants)
            ms = (time.perf_counter() - t1) * 1000
            exp = {str(e) for e in q.get("expected_ids", [])}
            row: dict[str, Any] = {
                "type": q["query_type"], "unanswerable": not exp, "abstained": bool(abstained or not ret),
                "ms": round(ms, 3), "returned": ret, "scores": scores,
            }
            if exp:
                row.update(_query_metrics(ret, exp))
            rows[str(q["query_id"])] = row
    finally:
        set_retrieval_override(None)
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)  # bytes on macOS
    return {"arm": {k: v for k, v in arm.items()}, "load_s": round(load_s, 3), "peak_rss_mb": round(rss_mb, 1),
            "rows": rows}


def summarise(rows: dict[str, dict[str, Any]], ids: set[str]) -> dict[str, Any]:
    sel = [v for k, v in rows.items() if k in ids]
    ans = [v for v in sel if not v["unanswerable"]]
    out: dict[str, Any] = {m: round(float(np.mean([v[m] for v in ans])), 4) for m in METRICS}
    tp = sum(1 for v in sel if v["unanswerable"] and v["abstained"])
    fn = sum(1 for v in sel if v["unanswerable"] and not v["abstained"])
    fp = sum(1 for v in ans if v["abstained"])
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    ms = np.array([v["ms"] for v in sel])
    out.update(
        abst_p=round(p, 4), abst_r=round(r, 4), abst_f1=round(2 * p * r / (p + r), 4) if p + r else 0.0,
        false_abstain=fp, n_answerable=len(ans), n_unanswerable=tp + fn,
        p50_ms=round(float(np.percentile(ms, 50)), 2), p95_ms=round(float(np.percentile(ms, 95)), 2),
    )
    out["by_type"] = {
        t: {m: round(float(np.mean([v[m] for v in ans if v["type"] == t])), 4) for m in ("r5", "ndcg5", "mrr")}
        for t in sorted({v["type"] for v in ans})
    }
    return out


def paired_ci(
    base: dict[str, dict[str, Any]], arm: dict[str, dict[str, Any]], ids: set[str], metric: str,
    n_boot: int = 10_000, seed: int = 42,
) -> dict[str, Any]:
    """Paired bootstrap 95% CI of mean(arm - base) over answerable queries in `ids`."""
    keys = sorted(k for k in ids if not base[k]["unanswerable"])
    d = np.array([arm[k][metric] - base[k][metric] for k in keys])
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), size=(n_boot, len(d)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean_diff": round(float(d.mean()), 4), "ci95": [round(float(lo), 4), round(float(hi), 4)],
            "better": bool(lo > 0), "worse": bool(hi < 0), "n": int(len(d))}


def run_experiments(
    arm_paths: list[Path], baseline_path: Optional[Path] = None, output: Optional[Path] = None,
    bench: Optional[Path] = None,
) -> dict[str, Any]:
    """Arms over the frozen benchmark, or over the labelled set `bench` (reported as one split, `test`)."""
    queries = load_labelled(bench) if bench else load_queries()
    ids = {str(q["query_id"]) for q in queries}
    split = {"test": ids, "all": ids} if bench else load_split()
    base_run = run_arm(load_arm(baseline_path), queries) if baseline_path else None
    results: dict[str, Any] = {"split_counts": {s: len(v) for s, v in split.items()}, "arms": {}}
    if base_run:
        results["baseline"] = base_run["arm"]["id"]
    for path in arm_paths:
        run = run_arm(load_arm(path), queries)
        entry: dict[str, Any] = {
            "config": run["arm"], "load_s": run["load_s"], "peak_rss_mb": run["peak_rss_mb"],
            "summary": {s: summarise(run["rows"], ids) for s, ids in split.items()},
        }
        if base_run:
            entry["vs_baseline"] = {
                s: {m: paired_ci(base_run["rows"], run["rows"], split[s], m) for m in CI_METRICS}
                for s in ("tune", "test") if s in split
            }
        entry["rows"] = run["rows"]
        results["arms"][run["arm"]["id"]] = entry
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    return results


def format_table(results: dict[str, Any], split: str = "test") -> str:
    lines = [
        f"| Arm ({split}) | R@1 | R@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abst F1 | FA | p50 ms | p95 ms | load s "
        "| ΔnDCG@5 vs base |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for arm_id, e in results["arms"].items():
        s = e["summary"][split]
        ci = e.get("vs_baseline", {}).get(split, {}).get("ndcg5")
        ci_txt = f"{ci['mean_diff']:+.4f} [{ci['ci95'][0]:+.4f}, {ci['ci95'][1]:+.4f}]" if ci else "-"
        lines.append(
            f"| {arm_id} | {s['r1']:.3f} | {s['r5']:.3f} | {s['p5']:.3f} | {s['map5']:.3f} | {s['mrr']:.3f} | "
            f"{s['ndcg5']:.3f} | {s['abst_f1']:.3f} | {s['false_abstain']} | {s['p50_ms']:.1f} | {s['p95_ms']:.1f} | "
            f"{e['load_s']:.1f} | {ci_txt} |"
        )
    return "\n".join(lines)
