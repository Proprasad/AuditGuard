"""
Human review of the regulatory corpus (audit area 13). A person checks each passage against its official source and
records `verified`, `corrected` (new text, clause number and/or effective date) or `rejected` (with a reason, and
optionally the passage that replaces it, e.g. an internal SOP that now carries the guidance). Decisions are appended to
`data/regulatory_corpus/review_log.jsonl` (the provenance log) and applied by `build_corpus_v2` on every rebuild, so
the generated corpus can never claim `human_verified: true` without a named reviewer, a time and the source checked.

Nothing here decides on a person's behalf: an empty log leaves the corpus exactly as generated.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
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


def _check_fields(
    passage_id: str, decision: str, reason: str, corrected_text: Optional[str], clause_number: Optional[str],
    effective_date: Optional[str], replaced_by: Optional[str],
) -> None:
    corrections = [x for x in (corrected_text, clause_number, effective_date) if (x or "").strip()]
    if decision == "corrected" and not corrections:
        raise CorpusReviewError("a corrected decision needs the corrected text, clause number or effective date")
    if decision != "corrected" and corrections:
        raise CorpusReviewError("corrected text, clause number and effective date go with --decision corrected")
    if decision == "rejected" and not reason.strip():
        raise CorpusReviewError("a rejected decision needs a reason")
    if replaced_by and decision != "rejected":
        raise CorpusReviewError("--replaced-by goes with --decision rejected")
    if replaced_by and replaced_by.strip() == passage_id:
        raise CorpusReviewError("a passage cannot replace itself")
    if effective_date and effective_date.strip():
        try:
            date.fromisoformat(effective_date.strip())
        except ValueError as exc:
            raise CorpusReviewError(f"effective date must be YYYY-MM-DD, got {effective_date!r}") from exc


def record_decision(
    passage_id: str,
    decision: str,
    *,
    reviewer: str,
    source_checked: str,
    reason: str = "",
    corrected_text: Optional[str] = None,
    clause_number: Optional[str] = None,
    effective_date: Optional[str] = None,
    replaced_by: Optional[str] = None,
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
    _check_fields(passage_id, decision, reason, corrected_text, clause_number, effective_date, replaced_by)
    if known_ids is not None and passage_id not in known_ids:
        raise CorpusReviewError(f"unknown passage_id {passage_id!r}")
    if replaced_by and known_ids is not None and replaced_by.strip() not in known_ids:
        raise CorpusReviewError(f"unknown replacement passage_id {replaced_by!r} (add it to the corpus first)")
    entry = {
        "passage_id": passage_id, "decision": decision, "reviewer": reviewer.strip(),
        "reviewed_at": datetime.now(timezone.utc).isoformat(), "source_checked": source_checked.strip(),
        "reason": reason.strip(),
    }
    if (corrected_text or "").strip():
        entry["corrected_text"] = " ".join(str(corrected_text).split())
    if (clause_number or "").strip():
        entry["clause_number"] = " ".join(str(clause_number).split())
    if (effective_date or "").strip():
        entry["effective_date"] = str(effective_date).strip()
    if (replaced_by or "").strip():
        entry["replaced_by"] = str(replaced_by).strip()
    with (path or REVIEW_LOG).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def replacements(path: Optional[Path] = None) -> dict[str, str]:
    """`rejected passage -> passage that replaces it`, for rejections that name one (e.g. to relabel benchmarks)."""
    return {pid: str(d["replaced_by"]) for pid, d in latest_decisions(path).items()
            if d["decision"] == "rejected" and d.get("replaced_by")}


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
        for field in ("text", "clause_number", "effective_date"):  # the log keeps new text under corrected_text
            value = d.get("corrected_text") if field == "text" else d.get(field)
            if d["decision"] == "corrected" and value:
                new[field] = value
        new.update(human_verified=True, reviewed_by=d["reviewer"], reviewed_at=d["reviewed_at"],
                   source_checked=d["source_checked"], review_decision=d["decision"])
        out.append(new)
    return out


def progress(passages: list[dict[str, Any]], path: Optional[Path] = None) -> dict[str, Any]:
    """Review counts. A rebuilt corpus no longer holds rejected passages, so those are counted from the log."""
    decisions = latest_decisions(path)
    in_corpus = {str(p["passage_id"]) for p in passages}
    regulatory = [str(p["passage_id"]) for p in passages if p.get("source_type") == "regulatory"]
    removed = [pid for pid, d in decisions.items() if d["decision"] == "rejected" and pid not in in_corpus]
    done = [pid for pid in regulatory if pid in decisions] + removed
    by_decision: dict[str, int] = {k: 0 for k in DECISIONS}
    for pid in done:
        by_decision[decisions[pid]["decision"]] += 1
    return {"regulatory_passages": len(regulatory) + len(removed), "reviewed": len(done), **by_decision,
            "replaced_by_another_passage": len(replacements(path)),
            "reviewers": sorted({str(d["reviewer"]) for d in decisions.values()})}
