"""
Refit the weighted reranker's feature weights (`retrieval.rerank_weights`) on the TUNE split only (RAG review D1:
the weighted reranker is now only an experiment arm: the shipped pipeline always uses the cross-encoder).
Test is never used to fit.

Coordinate search: each weight (not `id_hit`) is scaled by a grid of multipliers while the others stay fixed; a
candidate is kept when it improves, on tune, (nDCG@5, MRR, Recall@5) in that order. Two passes. Prints the refit
weights and tune/test metrics with paired 95% CIs against the current weights.

    python -m eval.retrieval_weights_refit --pipeline-config config/experiments/retrieval/<weighted-reranker arm>.yaml
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from eval.retrieval_experiments import arm_policy, load_arm, load_queries, load_split, paired_ci, run_arm, summarise

MULTIPLIERS = tuple(Decimal(m) / 100 for m in range(50, 155, 10))
KEYS = ("rrf", "bm25", "dense", "coverage", "bigram", "title")


def _objective(s: dict[str, Any]) -> tuple[float, float, float]:
    return (s["ndcg5"], s["mrr"], s["r5"])


def refit(arm_path: Path, passes: int = 2) -> dict[str, Any]:
    arm, split = load_arm(arm_path), load_split()
    queries = [q for q in load_queries() if q["query_id"] in split["tune"]]
    current = {k: Decimal(str(v)) for k, v in arm_policy(arm["retrieval"], arm["base"]).rerank_weights
               .model_dump().items() if k in KEYS}

    def with_weights(w: dict[str, Decimal]) -> dict[str, Any]:
        return {**arm, "retrieval": {**arm["retrieval"], "rerank_weights": {k: str(v) for k, v in w.items()}}}

    best = dict(current)
    best_s = summarise(run_arm(with_weights(best), queries)["rows"], split["tune"])
    for _ in range(passes):
        for key in KEYS:
            for m in MULTIPLIERS:
                cand = {**best, key: (current[key] * m).quantize(Decimal("0.01"))}
                s = summarise(run_arm(with_weights(cand), queries)["rows"], split["tune"])
                if _objective(s) > _objective(best_s):
                    best, best_s = cand, s
    all_q = load_queries()
    cur_rows = run_arm(with_weights(current), all_q)["rows"]
    new_rows = run_arm(with_weights(best), all_q)["rows"]
    keep = ("r1", "r5", "ndcg5", "mrr", "abst_f1", "false_abstain")
    return {
        "arm": arm["id"], "current": {k: str(v) for k, v in current.items()},
        "refit": {k: str(v) for k, v in best.items()},
        "changed": {k: [str(current[k]), str(best[k])] for k in KEYS if current[k] != best[k]},
        "current_metrics": {s: {k: v for k, v in summarise(cur_rows, split[s]).items() if k in keep}
                            for s in ("tune", "test")},
        "refit_metrics": {s: {k: v for k, v in summarise(new_rows, split[s]).items() if k in keep}
                          for s in ("tune", "test")},
        "refit_vs_current": {s: {m: paired_ci(cur_rows, new_rows, split[s], m) for m in ("r5", "ndcg5", "mrr")}
                             for s in ("tune", "test")},
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pipeline-config", required=True)
    p.add_argument("--output", default=None)
    a = p.parse_args()
    res = refit(Path(a.pipeline_config))
    if a.output:
        Path(a.output).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "refit_vs_current"}, indent=1))
    for s, cis in res["refit_vs_current"].items():
        print(s, {m: (c["mean_diff"], c["ci95"]) for m, c in cis.items()})


if __name__ == "__main__":
    main()
