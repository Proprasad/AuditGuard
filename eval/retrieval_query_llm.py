"""
R5 query-side LLM arms for the RAG review: HyDE, multi-query and step-back (`config/prompts/retrieval_query_arms.yaml`).

For each benchmark query the LLM writes retrieval inputs (a hypothetical passage, 3 rephrasings, or one broader
question). Each input is searched with the configured pipeline and the ranked lists are fused with the original query's
list by reciprocal rank fusion (`retrieval.rrf_k`); abstention is decided by the original query alone. Generated text
is only ever a search input: it is never returned, cited or stored as evidence.

Generations go through `LLMClient` with a cassette: record once (`--llm record`, local model), then replay keylessly.

    python -m eval.retrieval_query_llm --llm record --cassette eval/cassettes/retrieval_r5_queries.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

import yaml

from src.config import get_policy
from src.llm.client import LLMClient
from src.mcp_servers import compliance_kb as kb
from src.mcp_servers.retrieval_text import retrieval_settings

PROMPTS_PATH = Path("config/prompts/retrieval_query_arms.yaml")
ARMS = ("hyde", "multi_query", "step_back")


def _prompts() -> dict[str, str]:
    return dict(yaml.safe_load(PROMPTS_PATH.read_text(encoding="utf-8")))


def _parse(arm: str, text: str) -> list[str]:
    lines = [ln.strip(" -*\t") for ln in text.strip().splitlines() if ln.strip(" -*\t")]
    if arm == "multi_query":
        return lines[:3]
    if arm == "step_back":
        return lines[:1]
    return [" ".join(lines)] if lines else []


async def generate_variants(queries: list[str], arm: str, client: LLMClient) -> dict[str, list[str]]:
    """`query -> generated retrieval inputs` for one arm (sequential: the local model serves one request at a time)."""
    p = _prompts()
    model = get_policy().model_for("c1_investigator").model_id
    out: dict[str, list[str]] = {}
    for q in queries:
        resp = await client.chat(
            [{"role": "system", "content": p["system"]}, {"role": "user", "content": p[arm].format(query=q)}],
            model=model, temperature="0", max_tokens=256, seed=42,
        )
        out[q] = _parse(arm, resp.text or "")
    return out


def fused_search(query: str, variants: list[str], *, top_k: int, mode: str) -> tuple[list[str], list[float], bool]:
    """Original query + generated inputs, fused by RRF; abstains exactly when the original query abstains."""
    idx = kb.get_regulatory_index()
    base, abstained, _ = idx.search_with_status(query, top_k=top_k, mode=mode)
    if abstained:
        return [], [], True
    rrf_k = retrieval_settings().rrf_k
    scores: dict[str, float] = {}
    for hits in [base] + [idx.search_with_status(v, top_k=top_k, mode=mode)[0] for v in variants if v]:
        for rank, c in enumerate(hits, start=1):
            scores[c.clause_id] = scores.get(c.clause_id, 0.0) + 1.0 / (rrf_k + rank)
    ranked = sorted(scores, key=lambda cid: -scores[cid])[:top_k]
    top = max(scores.values(), default=1.0) or 1.0
    return ranked, [round(scores[c] / top, 4) for c in ranked], False


def load_all_variants(llm_mode: str, cassette: str, queries: list[str]) -> dict[str, dict[str, list[str]]]:
    client = LLMClient(mode=llm_mode, cassette_path=cassette, run_id="retrieval_r5_queries")  # type: ignore[arg-type]

    async def run() -> dict[str, dict[str, list[str]]]:
        return {arm: await generate_variants(queries, arm, client) for arm in ARMS}

    return asyncio.run(run())


def main() -> None:
    import json

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--llm", default="replay", choices=("record", "replay"))
    ap.add_argument("--cassette", default="eval/cassettes/retrieval_r5_queries.jsonl")
    ap.add_argument("--output", default="runs/rag_review/wave2/r5_variants.json")
    a = ap.parse_args()
    bench = [json.loads(ln) for ln in Path("eval/retrieval_bench_v2.jsonl").read_text().splitlines() if ln.strip()]
    variants = load_all_variants(a.llm, a.cassette, [str(q["query"]) for q in bench])
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(variants, indent=1), encoding="utf-8")
    print({arm: sum(1 for v in d.values() if v) for arm, d in variants.items()})


def search_rows(arm: str, variants: dict[str, list[str]], queries: list[dict[str, Any]], mode: str, top_k: int
                ) -> dict[str, tuple[list[str], list[float], bool]]:
    return {str(q["query_id"]): fused_search(str(q["query"]), variants.get(str(q["query"]), []), top_k=top_k, mode=mode)
            for q in queries}


if __name__ == "__main__":
    main()
