"""
R6: refit the builtin abstention thresholds on the TUNE split only (RAG review). Test is never used for fitting.

Coordinate search: each threshold in `retrieval.abstention` is scaled by a grid of multipliers while the others stay
fixed; a candidate is kept when it improves, on tune, (abstention F1, -false abstentions, Recall@5) in that order.
Two passes. Prints the refit thresholds plus tune and test metrics for the current and the refit values.

    python -m eval.retrieval_abstention_refit --pipeline-config config/experiments/retrieval/R0-hybrid_rrf_rerank.yaml
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from eval.retrieval_experiments import load_arm, load_queries, load_split, run_arm, summarise

MULTIPLIERS = tuple(Decimal(m) / 100 for m in range(70, 135, 5))
DECIMAL_KEYS = ("bm25_min", "bm25_soft_min", "bm25_per_token", "dense_min", "coverage_min", "short_query_bm25_min",
                "short_query_dense_min", "low_term_dense_min")


def _objective(s: dict[str, Any]) -> tuple[float, int, float]:
    return (s["abst_f1"], -s["false_abstain"], s["r5"])


def refit(arm_path: Path, passes: int = 2) -> dict[str, Any]:
    arm, split = load_arm(arm_path), load_split()
    queries = [q for q in load_queries() if q["query_id"] in split["tune"]]
    from src.config import get_policy

    current = {k: Decimal(str(v)) for k, v in get_policy().retrieval.abstention.model_dump().items()
               if k in DECIMAL_KEYS}
    best = dict(current)

    def score(th: dict[str, Decimal]) -> dict[str, Any]:
        a = {**arm, "retrieval": {**arm["retrieval"], "abstention": {k: str(v) for k, v in th.items()}}}
        return summarise(run_arm(a, queries)["rows"], split["tune"])

    best_s = score(best)
    for _ in range(passes):
        for key in DECIMAL_KEYS:
            for m in MULTIPLIERS:
                cand = {**best, key: (current[key] * m).quantize(Decimal("0.01"))}
                s = score(cand)
                if _objective(s) > _objective(best_s):
                    best, best_s = cand, s
    all_q = load_queries()

    def both(th: dict[str, Decimal]) -> dict[str, Any]:
        a = {**arm, "retrieval": {**arm["retrieval"], "abstention": {k: str(v) for k, v in th.items()}}}
        rows = run_arm(a, all_q)["rows"]
        return {s: {k: v for k, v in summarise(rows, split[s]).items() if k in ("r5", "ndcg5", "abst_p", "abst_r",
                                                                                 "abst_f1", "false_abstain")}
                for s in ("tune", "test")}

    return {"arm": arm["id"], "current": {k: str(v) for k, v in current.items()},
            "refit": {k: str(v) for k, v in best.items()},
            "changed": {k: [str(current[k]), str(best[k])] for k in DECIMAL_KEYS if current[k] != best[k]},
            "current_metrics": both(current), "refit_metrics": both(best)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pipeline-config", required=True)
    p.add_argument("--output", default=None)
    a = p.parse_args()
    res = refit(Path(a.pipeline_config))
    if a.output:
        Path(a.output).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
