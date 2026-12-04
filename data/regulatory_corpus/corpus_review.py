"""
Human review of the regulatory corpus (audit area 13). A person checks each passage against its official source and
records `verified`, `corrected` (with the corrected text) or `rejected` (with a reason). Decisions are appended to
`data/regulatory_corpus/review_log.jsonl` (the provenance log) and applied by `build_corpus_v2` on every rebuild, so
the generated corpus can never claim `human_verified: true` without a named reviewer, a time and the source checked.

Nothing here decides on a person's behalf: an empty log leaves the corpus exactly as generated.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

REVIEW_LOG = Path(__file__).resolve().parent / "review_log.jsonl"
DECISIONS = ("verified", "corrected", "rejected")


class CorpusReviewError(ValueError):
    """A review decision is incomplete or refers to an unknown passage."""


def load_log(path: Optional[Path] = None) -> list[dict[str, Any]]:
    path = path or REVIEW_LOG
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def latest_decisions(path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """The most recent decision per passage (later entries supersede earlier ones)."""
    latest: dict[str, dict[str, Any]] = {}
    for entry in load_log(path):
        latest[str(entry["passage_id"])] = entry
    return latest


def record_decision(
    passage_id: str,
    decision: str,
    *,
    reviewer: str,
    source_checked: str,
    reason: str = "",
    corrected_text: Optional[str] = None,
    known_ids: Optional[set[str]] = None,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    """Append one human decision to the provenance log (refused when any required field is missing)."""
    if decision not in DECISIONS:
        raise CorpusReviewError(f"decision must be one of {DECISIONS}")
    if not reviewer.strip():
        raise CorpusReviewError("a named reviewer is required")
    if not source_checked.strip():
        raise CorpusReviewError("record the official source you checked (URL or citation)")
    if decision == "corrected" and not (corrected_text or "").strip():
        raise CorpusReviewError("a corrected decision needs the corrected text")
    if decision == "rejected" and not reason.strip():
        raise CorpusReviewError("a rejected decision needs a reason")
    if known_ids is not None and passage_id not in known_ids:
        raise CorpusReviewError(f"unknown passage_id {passage_id!r}")
    entry = {
        "passage_id": passage_id, "decision": decision, "reviewer": reviewer.strip(),
        "reviewed_at": datetime.now(timezone.utc).isoformat(), "source_checked": source_checked.strip(),
        "reason": reason.strip(),
    }
    if decision == "corrected":
        entry["corrected_text"] = " ".join(str(corrected_text).split())
    with (path or REVIEW_LOG).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def apply_reviews(passages: list[dict[str, Any]], path: Optional[Path] = None) -> list[dict[str, Any]]:
    """Corpus rows with human decisions applied; rows without a decision are returned unchanged."""
    decisions = latest_decisions(path)
    if not decisions:
        return passages
    out: list[dict[str, Any]] = []
    for rec in passages:
        d = decisions.get(str(rec["passage_id"]))
        if d is None:
            out.append(rec)
            continue
        if d["decision"] == "rejected":
            continue
        new = dict(rec)
        if d["decision"] == "corrected":
            new["text"] = d["corrected_text"]
        new.update(human_verified=True, reviewed_by=d["reviewer"], reviewed_at=d["reviewed_at"],
                   source_checked=d["source_checked"], review_decision=d["decision"])
        out.append(new)
    return out


def progress(passages: list[dict[str, Any]], path: Optional[Path] = None) -> dict[str, Any]:
    regulatory = [p for p in passages if p.get("source_type") == "regulatory"]
    decisions = latest_decisions(path)
    done = [p for p in regulatory if str(p["passage_id"]) in decisions]
    by_decision: dict[str, int] = {k: 0 for k in DECISIONS}
    for p in done:
        by_decision[decisions[str(p["passage_id"])]["decision"]] += 1
    return {"regulatory_passages": len(regulatory), "reviewed": len(done), **by_decision,
            "reviewers": sorted({str(d["reviewer"]) for d in decisions.values()})}
