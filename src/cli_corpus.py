"""
`auditguard corpus ...`: human verification of the regulatory corpus (audit area 13).

A reviewer opens each passage's official source, compares the text, and records a decision with their name and the
source they checked. Decisions go to `data/regulatory_corpus/review_log.jsonl`; `corpus rebuild` regenerates the corpus
(applying them) and, with `--ingest`, re-loads Qdrant. The tool never marks anything verified on its own.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import typer

corpus_app = typer.Typer(name="corpus", help="Human review of the regulatory corpus (verify / correct / reject)")
CORPUS = Path("data/regulatory_corpus/indian_aml_corpus.jsonl")
_TEXT_FILE = typer.Option(None, "--text-file", help="Corrected passage text (for corrected)")
_CLAUSE = typer.Option(None, "--clause-number", help="Corrected clause reference, e.g. 'Chapter IV, Para 12 (...)'")
_EFFECTIVE = typer.Option(None, "--effective-date", help="Corrected effective date of the text, YYYY-MM-DD")
_REPLACED_BY = typer.Option(None, "--replaced-by", help="For rejected: the passage that now carries its content")


def _passages() -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in CORPUS.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _known_ids() -> set[str]:
    """Passages in the corpus plus any already in the review log (a rejected passage can still be re-decided)."""
    from data.regulatory_corpus.corpus_review import latest_decisions

    return {p["passage_id"] for p in _passages()} | set(latest_decisions())


def _show(p: dict[str, Any]) -> None:
    typer.echo(
        f"{p['passage_id']}  [{p.get('review_decision') or ('verified' if p.get('human_verified') else 'pending')}]\n"
        f"  document : {p.get('doc_title')}\n  clause   : {p.get('clause_number')}\n"
        f"  effective: {p.get('effective_date')}\n  source   : {p.get('source_url')}\n\n{p['text']}\n"
    )


@corpus_app.command("next")
def next_cmd(count: int = typer.Option(1, "--count", help="How many pending passages to show")) -> None:
    """Show the next regulatory passages nobody has reviewed yet."""
    from data.regulatory_corpus.corpus_review import latest_decisions

    done = set(latest_decisions())
    pending = [p for p in _passages() if p.get("source_type") == "regulatory" and p["passage_id"] not in done]
    if not pending:
        typer.echo("No pending regulatory passages.")
        return
    for p in pending[:count]:
        _show(p)
    typer.echo(f"{len(pending)} pending. Record a decision with: corpus decide <passage_id> --decision ...")


@corpus_app.command("show")
def show_cmd(passage_id: str) -> None:
    """Show one passage with its provenance."""
    from data.regulatory_corpus.corpus_review import latest_decisions

    found = [p for p in _passages() if p["passage_id"] == passage_id]
    if found:
        _show(found[0])
        return
    decided = latest_decisions().get(passage_id)
    if decided and decided["decision"] == "rejected":
        typer.echo(f"{passage_id}  [rejected by {decided['reviewer']} at {decided['reviewed_at']}]\n"
                   f"  reason     : {decided['reason']}\n  replaced by: {decided.get('replaced_by') or '-'}")
        return
    typer.echo(f"unknown passage_id {passage_id!r}", err=True)
    raise typer.Exit(code=1)


@corpus_app.command("decide")
def decide_cmd(
    passage_id: str,
    decision: str = typer.Option(..., "--decision", help="verified | corrected | rejected"),
    reviewer: str = typer.Option(..., "--reviewer", help="Your name, recorded with the decision"),
    source_checked: str = typer.Option(..., "--source-checked", help="Official URL or citation you compared"),
    reason: str = typer.Option("", "--reason", help="Required for rejected; optional otherwise"),
    text_file: Optional[Path] = _TEXT_FILE,
    clause_number: Optional[str] = _CLAUSE,
    effective_date: Optional[str] = _EFFECTIVE,
    replaced_by: Optional[str] = _REPLACED_BY,
) -> None:
    """Record a human decision for one passage (appended to the provenance log)."""
    from data.regulatory_corpus.corpus_review import CorpusReviewError, record_decision

    corrected = text_file.read_text(encoding="utf-8") if text_file else None
    try:
        entry = record_decision(
            passage_id, decision, reviewer=reviewer, source_checked=source_checked, reason=reason,
            corrected_text=corrected, clause_number=clause_number, effective_date=effective_date,
            replaced_by=replaced_by, known_ids=_known_ids(),
        )
    except CorpusReviewError as exc:
        typer.echo(f"decision refused: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"{passage_id}: {entry['decision']} by {entry['reviewer']} at {entry['reviewed_at']}. "
               "Run `corpus rebuild` to apply.")


@corpus_app.command("progress")
def progress_cmd() -> None:
    """How many regulatory passages have a human decision."""
    from data.regulatory_corpus.corpus_review import progress

    typer.echo(json.dumps(progress(_passages()), indent=1))


@corpus_app.command("rebuild")
def rebuild_cmd(ingest: bool = typer.Option(False, "--ingest", help="Also re-load the Qdrant collection")) -> None:
    """Regenerate the corpus with the logged decisions applied (and optionally re-ingest Qdrant)."""
    from data.regulatory_corpus.build_corpus_v2 import build_corpus_v2

    summary = build_corpus_v2()
    typer.echo(f"corpus rebuilt: {summary['total_passages']} passages")
    if ingest:
        from qdrant_client import QdrantClient

        from src.config import get_policy, settings
        from src.mcp_servers.compliance_kb import get_regulatory_index, reset_regulatory_index
        from src.mcp_servers.vector_store import ingest as ingest_corpus

        reset_regulatory_index()
        res = ingest_corpus(QdrantClient(url=settings.qdrant_url, timeout=30), get_regulatory_index(),
                            get_policy().retrieval.qdrant_collection_prefix)
        typer.echo(f"Qdrant: {res}")
