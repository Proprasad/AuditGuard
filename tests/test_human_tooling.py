"""
Audit Wave 1, area 13: tooling for the human work (corpus verification, judge labels, retrieval labels, lesson
review). The tools record people's decisions with provenance; nothing is ever marked verified automatically.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from data.regulatory_corpus import corpus_review
from src.cli import app

CORPUS = Path("data/regulatory_corpus/indian_aml_corpus.jsonl")
runner = CliRunner()


def _corpus() -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in CORPUS.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_verified_regulatory_passages_always_name_a_reviewer() -> None:
    for p in _corpus():
        if p["source_type"] == "regulatory" and p.get("human_verified"):
            assert p.get("reviewed_by") and p.get("reviewed_at") and p.get("source_checked"), p["passage_id"]


def test_review_decisions_need_reviewer_source_and_details(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    ok = {"reviewer": "A. Reviewer", "source_checked": "https://example.gov/rule", "path": log}
    with pytest.raises(corpus_review.CorpusReviewError):
        corpus_review.record_decision("X", "verified", **{**ok, "reviewer": " "})
    with pytest.raises(corpus_review.CorpusReviewError):
        corpus_review.record_decision("X", "verified", **{**ok, "source_checked": ""})
    with pytest.raises(corpus_review.CorpusReviewError):
        corpus_review.record_decision("X", "corrected", **ok)
    with pytest.raises(corpus_review.CorpusReviewError):
        corpus_review.record_decision("X", "rejected", **ok)
    with pytest.raises(corpus_review.CorpusReviewError):
        corpus_review.record_decision("X", "verified", **ok, known_ids={"Y"})
    assert not log.exists()


def test_apply_reviews_verifies_corrects_and_rejects(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    rows = [{"passage_id": f"P{i}", "text": f"text {i}", "human_verified": False} for i in range(4)]
    assert corpus_review.apply_reviews(rows, path=log) == rows, "no decisions: corpus unchanged"
    common = {"reviewer": "R", "source_checked": "src", "path": log}
    corpus_review.record_decision("P0", "verified", **common)
    corpus_review.record_decision("P1", "corrected", **common, corrected_text="fixed  text")
    corpus_review.record_decision("P2", "rejected", **common, reason="not in the official text")
    corpus_review.record_decision("P0", "rejected", **common, reason="second look")  # later entry wins
    corpus_review.record_decision("P0", "verified", **common)
    out = {r["passage_id"]: r for r in corpus_review.apply_reviews(rows, path=log)}
    assert set(out) == {"P0", "P1", "P3"}
    assert out["P0"]["human_verified"] and out["P0"]["reviewed_by"] == "R"
    assert out["P0"]["review_decision"] == "verified"
    assert out["P1"]["text"] == "fixed text" and out["P1"]["review_decision"] == "corrected"
    assert out["P3"] == rows[3]
    assert corpus_review.progress([{**r, "source_type": "regulatory"} for r in rows], path=log)["reviewed"] == 3


def test_corpus_cli_decide_and_progress(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(corpus_review, "REVIEW_LOG", tmp_path / "log.jsonl")
    pid = next(p["passage_id"] for p in _corpus() if p["source_type"] == "regulatory")
    refused = runner.invoke(app, ["corpus", "decide", pid, "--decision", "verified", "--reviewer", "",
                                  "--source-checked", "x"])
    assert refused.exit_code == 1
    res = runner.invoke(app, ["corpus", "decide", pid, "--decision", "verified", "--reviewer", "Sanskriti Gupta",
                              "--source-checked", "https://www.indiacode.nic.in/handle/123456789/2036"])
    assert res.exit_code == 0, res.output
    prog = json.loads(runner.invoke(app, ["corpus", "progress"]).output)
    assert prog["reviewed"] == 1 and prog["reviewers"] == ["Sanskriti Gupta"]
    assert "pending" in runner.invoke(app, ["corpus", "next"]).output


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def test_label_progress_reports_kappa_only_past_twenty_shared_items(tmp_path: Path) -> None:
    from src.cli_labels import progress_summary

    head = ["worksheet_id", "annotator", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "comments"]
    rows = [[f"WS-{i:03d}", "Ann", str(1 + i % 5), "pass", "3", "4", "5", "pass", "2", ""] for i in range(19)]
    for i in (1, 2):
        _write_csv(tmp_path / f"worksheets_to_score_annotator_{i}.csv", head, rows)
        _write_csv(tmp_path / f"cases_to_annotate_annotator_{i}.csv", ["case_id", "annotator", "disposition"], [])
    out = progress_summary(tmp_path)
    assert out["annotator_1"]["worksheets_scored"] == 19 and isinstance(out["worksheet_kappa"], str)
    rows.append(["WS-999", "Ann", "4", "fail", "3", "4", "5", "pass", "2", ""])
    for i in (1, 2):
        _write_csv(tmp_path / f"worksheets_to_score_annotator_{i}.csv", head, rows)
    out = progress_summary(tmp_path)
    assert out["worksheet_kappa"]["G1"] == 1.0, "identical labels: perfect agreement"


def test_retrieval_label_helper_records_annotator(tmp_path: Path) -> None:
    f = tmp_path / "q.jsonl"
    f.write_text(json.dumps({"query_id": "C-1", "query": "tipping off; record retention", "needs_human_labels": True})
                 + "\n" + json.dumps({"query_id": "C-2", "query": "weather today", "needs_human_labels": True}) + "\n")
    pid = next(p["passage_id"] for p in _corpus() if p["source_type"] == "regulatory")
    res = runner.invoke(app, ["labels", "retrieval", str(f), "--annotator", "Gaurav Gangrade", "--hints", "3"],
                        input=f"{pid}\nnone\n")
    assert res.exit_code == 0, res.output
    rows = [json.loads(ln) for ln in f.read_text().splitlines()]
    assert rows[0]["expected_ids"] == [pid] and rows[0]["labelled_by"] == "Gaurav Gangrade"
    assert rows[1]["expected_ids"] == [] and rows[1]["unanswerable"] is True


def test_lesson_review_shows_provenance() -> None:
    res = runner.invoke(app, ["lessons", "review", "LES-22267B"])
    assert res.exit_code == 0 and "source trace: not recorded" in res.output and "--reviewer NAME" in res.output


def test_committed_playbook_offers_no_lesson_without_a_named_reviewer(tmp_path: Path) -> None:
    """Audit Wave 3: the script-approved lessons are withdrawn, and a person must decide before a re-freeze."""
    from src.reflexion import review

    data = review.load("config/reflexion_playbook.json")
    assert [x["lesson_id"] for x in data["lessons"] if x["status"] == "approved" and not x.get("reviewer")] == []
    assert {x["lesson_id"] for x in review.list_lessons(status="pending")} == {"LES-22267B", "LES-6B2801"}
    copy = tmp_path / "playbook.json"
    copy.write_text(json.dumps({**data, "frozen": False}), encoding="utf-8")
    with pytest.raises(review.ReviewError, match="pending"):
        review.freeze(copy, reviewer="Prasad Pawar")
