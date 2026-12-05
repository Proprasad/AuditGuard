"""
`auditguard labels ...`: progress of the human labelling the evaluation needs (audit area 13).

* `labels progress`: completed rows per annotator in `eval/human_labels/`, and Cohen's kappa between the two
  annotators once both have scored at least 20 of the same items (the guide's calibration bar).
* `labels retrieval FILE --annotator NAME`: label `expected_ids` for retrieval queries in a JSONL file (for example
  the compound-query draft). It shows the current top-10 passages as hints; the person decides.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import typer

labels_app = typer.Typer(name="labels", help="Human labelling progress and helpers (no automatic labels)")
LABELS = Path("eval/human_labels")
MIN_KAPPA_ITEMS = 20
CRITERIA = ("G1", "G2", "G3", "G4", "G5", "G6", "G7")
_DIR = typer.Option(LABELS, "--dir", help="Folder with the annotator CSVs")


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _complete(row: dict[str, str], fields: tuple[str, ...]) -> bool:
    return bool((row.get("annotator") or "").strip()) and all((row.get(f) or "").strip() for f in fields)


def progress_summary(labels_dir: Path = LABELS) -> dict[str, Any]:
    """Completion per file and, when both annotators reach the bar, kappa per criterion and for dispositions."""
    from eval.judge import cohens_kappa, criterion_kappa

    out: dict[str, Any] = {}
    ws = {i: {r["worksheet_id"]: r for r in _rows(labels_dir / f"worksheets_to_score_annotator_{i}.csv")
              if _complete(r, CRITERIA)} for i in (1, 2)}
    cs = {i: {r["case_id"]: r for r in _rows(labels_dir / f"cases_to_annotate_annotator_{i}.csv")
              if _complete(r, ("disposition",))} for i in (1, 2)}
    for i in (1, 2):
        out[f"annotator_{i}"] = {
            "worksheets_scored": len(ws[i]),
            "worksheets_total": len(_rows(labels_dir / f"worksheets_to_score_annotator_{i}.csv")),
            "cases_labelled": len(cs[i]),
            "cases_total": len(_rows(labels_dir / f"cases_to_annotate_annotator_{i}.csv")),
            "names": sorted({r["annotator"].strip() for r in [*ws[i].values(), *cs[i].values()]}),
        }
    shared_ws = sorted(set(ws[1]) & set(ws[2]))
    out["worksheet_kappa"] = (
        {c: round(criterion_kappa(c, [ws[1][w][c] for w in shared_ws], [ws[2][w][c] for w in shared_ws]), 4)
         for c in CRITERIA}
        if len(shared_ws) >= MIN_KAPPA_ITEMS else f"needs >= {MIN_KAPPA_ITEMS} shared worksheets ({len(shared_ws)})"
    )
    shared_cs = sorted(set(cs[1]) & set(cs[2]))
    out["case_disposition_kappa"] = (
        round(cohens_kappa([cs[1][c]["disposition"] for c in shared_cs], [cs[2][c]["disposition"] for c in shared_cs]),
              4)
        if len(shared_cs) >= MIN_KAPPA_ITEMS else f"needs >= {MIN_KAPPA_ITEMS} shared cases ({len(shared_cs)})"
    )
    return out


@labels_app.command("progress")
def progress_cmd(labels_dir: Path = _DIR) -> None:
    """Labelling completion per annotator, and kappa once the calibration bar is reached."""
    typer.echo(json.dumps(progress_summary(labels_dir), indent=1))


@labels_app.command("retrieval")
def retrieval_cmd(
    file: Path,
    annotator: str = typer.Option(..., "--annotator", help="Your name, recorded with each label"),
    hints: int = typer.Option(10, "--hints", help="Candidate passages shown per query"),
) -> None:
    """Label `expected_ids` for unlabelled queries in a JSONL file (blank answer skips; `q` quits and saves)."""
    from src.mcp_servers.compliance_kb import get_regulatory_index

    idx = get_regulatory_index()
    known = {c.clause_id for c in idx.clauses}
    rows = [json.loads(ln) for ln in file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for row in rows:
        if row.get("expected_ids") or not row.get("needs_human_labels", True):
            continue
        typer.echo(f"\n{row.get('query_id', '?')}: {row['query']}")
        for c in idx.search(str(row["query"]), top_k=hints, mode="hybrid_rrf"):
            typer.echo(f"   {c.clause_id:28s} {c.title[:70]}")
        answer = typer.prompt("expected passage IDs (comma-separated; 'none' if unanswerable)", default="")
        if answer.strip().lower() == "q":
            break
        if not answer.strip():
            continue
        ids = [] if answer.strip().lower() == "none" else [a.strip() for a in answer.split(",") if a.strip()]
        unknown = [i for i in ids if i not in known]
        if unknown:
            typer.echo(f"   unknown ids {unknown}: not saved for this query")
            continue
        row.update(expected_ids=ids, unanswerable=not ids, needs_human_labels=False, labelled_by=annotator,
                   labelled_at=datetime.now(timezone.utc).isoformat())
    file.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    typer.echo(f"saved {file}")
