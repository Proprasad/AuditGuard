"""
RAG review Wave 1: experiment knobs, the per-arm override and the measurement harness (docs/audit/RAG_REVIEW.md).

The knobs must not change the shipped pipeline: the defaults in config/models.yaml reproduce it exactly.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from eval.retrieval_experiments import _query_metrics, arm_policy, load_arm, paired_ci, run_arm, run_experiments
from src.config import get_policy
from src.mcp_servers import compliance_kb as kb
from src.mcp_servers.retrieval_text import (
    content_tokens,
    doc_family_filter,
    retrieval_settings,
    set_retrieval_override,
    split_compound,
)

ARMS = Path("config/experiments/retrieval")


@pytest.fixture(autouse=True)
def _clear_override() -> Any:
    set_retrieval_override(None)
    yield
    set_retrieval_override(None)


def _search(query: str, mode: str = "hybrid_rrf_rerank") -> list[str]:
    out = kb._sync_search_regulations(kb.SearchRegulationsInput(query=query, top_k=5, mode=mode))
    return [c.clause_id for c in out.clauses]


def test_shipped_pipeline_is_minilm_in_qdrant_and_wave1_base() -> None:
    r = get_policy().retrieval
    assert (r.reranker, r.rerank_shortlist, r.abstention_signal, str(r.reranker_abstain_min)) == (
        "cross-encoder/ms-marco-MiniLM-L-6-v2", 30, "reranker", "0.13")
    assert (r.keep_short_number_tokens, r.vector_store) == (False, "qdrant"), \
        "D4 not shipped (it changed rule-engine retrieval on dev cases)"
    assert r.dense_encoder == "sentence-transformers/all-MiniLM-L6-v2" and r.decomposition.separators == (";",)
    assert retrieval_settings() is r, "tests, evaluations and the app run the same pipeline: no keyless profile"
    old = arm_policy({}, base="wave1")
    assert (old.reranker, old.rerank_shortlist, old.keep_short_number_tokens, old.dense_encoder) == (
        "weighted", 15, False, r.dense_encoder), "Wave 1 arms now re-run on MiniLM: the LSA arm is gone"


def test_override_is_isolated_and_rebuilds_the_index() -> None:
    q = "customer due diligence for politically exposed persons"
    before = _search(q)
    assert before
    first_index = kb.get_regulatory_index()
    set_retrieval_override(arm_policy({"bm25_k1": "0.9", "bm25_b": "0.5"}))
    assert retrieval_settings().bm25_k1 == get_policy().retrieval.bm25_k1.__class__("0.9")
    assert kb.get_regulatory_index() is not first_index
    set_retrieval_override(None)
    assert retrieval_settings().reranker == "cross-encoder/ms-marco-MiniLM-L-6-v2", "back to the shipped pipeline"
    assert _search(q) == before


def test_reranker_none_is_plain_rrf_order() -> None:
    q = "structuring cash deposits below the reporting threshold"
    rrf = _search(q, mode="hybrid_rrf")
    assert rrf, "an in-domain query that reaches ranking"
    set_retrieval_override(arm_policy({"reranker": "none"}))
    assert _search(q, mode="hybrid_rrf_rerank") == rrf


def test_short_number_tokens_are_kept_only_when_enabled() -> None:
    assert content_tokens("Rule 9 PMLR") == ["pmlr"]
    set_retrieval_override(arm_policy({"keep_short_number_tokens": True}))
    assert content_tokens("Rule 9 PMLR") == ["9", "pmlr"]
    assert content_tokens("Rule 3(1)(b)") == ["3", "1"]


def test_doc_family_filter_restricts_to_the_named_family_and_falls_back() -> None:
    assert doc_family_filter("RBI KYC periodic updation") == ()  # off by default
    set_retrieval_override(arm_policy({"query_filter": "doc_family_rules"}))
    assert doc_family_filter("FIU-IND red flags for cash") == ("FIU-IND-",)
    assert set(doc_family_filter("PMLA and RBI obligations")) == {"RBI-", "PMLA-"}
    hits = _search("RBI periodic updation of customer due diligence")
    assert hits and all(h.startswith("RBI-") for h in hits)
    assert doc_family_filter("structuring below the reporting threshold") == ()


def test_split_compound_honours_configured_separators() -> None:
    assert split_compound("tipping off prohibition; record retention period") == [
        "tipping off prohibition", "record retention period"]
    assert split_compound("tipping off prohibition and record retention period") == [
        "tipping off prohibition and record retention period"]
    set_retrieval_override(arm_policy({"decomposition": {"separators": [";", " and "]}}))
    assert split_compound("tipping off prohibition and record retention period") == [
        "tipping off prohibition", "record retention period"]


def test_query_metrics_on_a_known_ranking() -> None:
    m = _query_metrics(["A", "X", "B", "Y", "Z"], {"A", "B"})
    assert m["r1"] == 1.0 and m["r5"] == 1.0 and m["p5"] == pytest.approx(0.4)
    assert m["map5"] == pytest.approx((1 / 1 + 2 / 3) / 2)
    assert m["mrr"] == 1.0 and 0 < m["ndcg5"] < 1


def test_paired_ci_flags_a_consistent_gain() -> None:
    base = {str(i): {"unanswerable": False, "r5": 0.5} for i in range(30)}
    better = {str(i): {"unanswerable": False, "r5": 1.0} for i in range(30)}
    ci = paired_ci(base, better, set(base), "r5", n_boot=500)
    assert ci["better"] and ci["mean_diff"] == 0.5
    assert not paired_ci(base, base, set(base), "r5", n_boot=500)["better"]


def test_frozen_split_is_stratified_and_matches_the_benchmark() -> None:
    split = json.loads(Path("eval/retrieval_bench_v2_split.json").read_text(encoding="utf-8"))
    bench = Path("eval/retrieval_bench_v2.jsonl").read_bytes()
    assert split["benchmark_sha256"] == hashlib.sha256(bench).hexdigest(), "benchmark changed after the split froze"
    assert not set(split["tune"]) & set(split["test"]) and len(split["tune"]) + len(split["test"]) == 110
    assert split["counts"]["unanswerable"] == {"tune": 13, "test": 9}


def test_r0_default_arm_reproduces_the_shipped_pipeline() -> None:
    arm = {**load_arm(ARMS / "R0-hybrid_rrf_rerank.yaml"), "base": "current"}  # R0 files keep their Wave-1 base
    assert arm["retrieval"] == {} and arm["mode"] == kb.DEFAULT_RETRIEVAL_MODE
    run = run_arm(arm, [{"query_id": "q", "query": "tipping off prohibition for reporting entities",
                         "query_type": "paraphrase", "expected_ids": ["PMLA-2002-S12-P04"]}])
    assert run["rows"]["q"]["returned"] == _search("tipping off prohibition for reporting entities")


def test_compound_draft_is_agent_shaped_and_unlabelled_rows_are_refused(tmp_path: Path) -> None:
    draft = Path("eval/retrieval_bench_compound_draft.jsonl")
    rows = [json.loads(ln) for ln in draft.read_text(encoding="utf-8").splitlines()]
    assert len(rows) >= 20 and len({r["query"] for r in rows}) == len(rows)
    for r in rows:
        assert len(split_compound(r["query"])) >= 2, "`;`-joined, so decomposition fires as it does for agents"
        if r["needs_human_labels"]:
            assert "expected_ids" not in r, "no machine-written labels"
    unlabelled = tmp_path / "unlabelled.jsonl"
    unlabelled.write_text(json.dumps({"query_id": "q1", "query": "a; b", "needs_human_labels": True}) + "\n")
    with pytest.raises(ValueError, match="no human labels"):
        run_experiments([ARMS / "R5b-decomposition-on.yaml"], bench=unlabelled)


def test_labelled_compound_set_measures_decomposition(tmp_path: Path) -> None:
    labelled = tmp_path / "labelled.jsonl"
    row = {"query_id": "q1", "query_type": "compound", "needs_human_labels": False,
           "expected_ids": ["PMLR-2005-R8-P02"],
           "query": "How many working days to file an STR; may the customer be told a report was filed?"}
    labelled.write_text(json.dumps(row) + "\n")
    arm = tmp_path / "weighted.yaml"
    arm.write_text("retrieval: {reranker: weighted, abstention_signal: builtin}\n")
    out = run_experiments([arm], baseline_path=arm, bench=labelled)["arms"]["weighted"]
    assert out["summary"]["test"]["n_answerable"] == 1 and set(out["vs_baseline"]) == {"test"}
    assert list(out["summary"]["test"]["by_type"]) == ["compound"]


def test_report_cli_honours_bench_and_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Without --pipeline-config, --bench and --output were silently ignored (the frozen benchmark was scored)."""
    from eval.retrieval_eval import main

    rows = [json.loads(ln) for ln in Path("eval/retrieval_bench_v2.jsonl").read_text(encoding="utf-8").splitlines()]
    bench = tmp_path / "bench.jsonl"
    bench.write_text("".join(json.dumps(r) + "\n" for r in rows[:6]), encoding="utf-8")
    out = tmp_path / "summary.json"
    main(["--bench", str(bench), "--output", str(out)])
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["benchmark_path"] == str(bench) and summary["total_queries"] == 6
    assert str(bench) in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--split", "test"])
