"""Audit Wave 1, area 8: RAGAS ID-based context precision/recall agree with our own retrieval metrics."""

from __future__ import annotations

import pytest

pytest.importorskip("ragas")

from eval import ragas_eval  # noqa: E402


def test_ragas_id_metrics_agree_with_ours(monkeypatch: pytest.MonkeyPatch) -> None:
    queries = [q for q in ragas_eval.load_queries() if q.get("expected_ids")][:12]
    monkeypatch.setattr(ragas_eval, "load_queries", lambda: queries)
    out = ragas_eval.evaluate()
    assert out["recall_disagreements"] == []
    s = out["splits"]["all"]
    assert s["n_answerable"] == 12
    assert s["ragas_id_context_recall"] == s["our_context_recall_at_5"]
    assert s["ragas_id_context_precision"] == s["our_precision_at_5"], "5 passages returned for answerable queries"
