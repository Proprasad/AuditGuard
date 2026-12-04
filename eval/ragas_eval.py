"""
RAGAS retrieval metrics for compliance-kb (audit area 8), next to our own, on the frozen tune/test split.

ID-based and deterministic (no LLM, CI-safe): RAGAS `IDBasedContextPrecision` and `IDBasedContextRecall` over the
passage IDs `search_regulations` returns, against the benchmark's `expected_ids` (answerable queries only). RAGAS
precision divides by the number of passages returned; our P@5 divides by 5, so they differ when fewer than 5 come back.
RAGAS recall should equal our context recall@5 exactly; any disagreement is printed.

    python -m eval.ragas_eval                       # keyless profile (what CI runs)
    RETRIEVAL_PROFILE=default python -m eval.ragas_eval --output runs/rag_review/ragas_default.json

Needs the optional `[eval]` extra (`ragas`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

from eval.retrieval_experiments import load_queries, load_split


def _ours(ret: list[str], exp: set[str]) -> tuple[float, float]:
    top = ret[:5]
    return len(exp & set(top)) / 5, len(exp & set(top)) / len(exp)


def evaluate(top_k: int = 5) -> dict[str, Any]:
    from ragas.dataset_schema import SingleTurnSample
    from ragas.metrics import IDBasedContextPrecision, IDBasedContextRecall

    from src.mcp_servers import compliance_kb as kb
    from src.mcp_servers.retrieval_text import active_profile

    precision, recall = IDBasedContextPrecision(), IDBasedContextRecall()
    split = load_split()
    rows: dict[str, dict[str, Any]] = {}
    for q in load_queries():
        exp = {str(e) for e in q.get("expected_ids", [])}
        if not exp:
            continue
        out = kb._sync_search_regulations(kb.SearchRegulationsInput(query=str(q["query"]), top_k=top_k))
        ret = [c.clause_id for c in out.clauses]
        sample = SingleTurnSample(retrieved_context_ids=ret, reference_context_ids=sorted(exp))
        r_prec = asyncio.run(precision.single_turn_ascore(sample)) if ret else 0.0
        r_rec = asyncio.run(recall.single_turn_ascore(sample))
        p5, ctx_rec = _ours(ret, exp)
        rows[str(q["query_id"])] = {"ragas_precision": float(r_prec), "ragas_recall": float(r_rec),
                                    "p5": p5, "ctx_recall": ctx_rec, "n_returned": len(ret)}
    summary: dict[str, Any] = {"retrieval_profile": active_profile(), "top_k": top_k, "splits": {}}
    for name in ("tune", "test", "all"):
        sel = [v for k, v in rows.items() if k in split[name]]
        n = max(len(sel), 1)
        summary["splits"][name] = {
            "n_answerable": len(sel),
            "ragas_id_context_precision": round(sum(v["ragas_precision"] for v in sel) / n, 4),
            "ragas_id_context_recall": round(sum(v["ragas_recall"] for v in sel) / n, 4),
            "our_precision_at_5": round(sum(v["p5"] for v in sel) / n, 4),
            "our_context_recall_at_5": round(sum(v["ctx_recall"] for v in sel) / n, 4),
        }
    summary["recall_disagreements"] = [k for k, v in rows.items() if abs(v["ragas_recall"] - v["ctx_recall"]) > 1e-9]
    summary["rows"] = rows
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=None)
    a = ap.parse_args()
    os.environ.setdefault("RETRIEVAL_PROFILE", "keyless")
    res = evaluate()
    if a.output:
        Path(a.output).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
