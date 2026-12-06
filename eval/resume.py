"""Resumable experiment runs for `eval/run_eval.py`.

A run directory `runs/<run_id>/` keeps one scored JSON file per (spec label, repeat, case). With `--resume`, a case
whose file already exists — same case, mode and seed, parseable JSON — is reused instead of re-run, so a run that
stopped part-way (for example, the provider refused further spend) only pays for the cases that are missing.

`run_manifest.json` pins what the run measures (experiment, split, repeats, LLM mode, seed, case limit, budgets, and
the configuration fingerprint: prompt versions, config and corpus hashes; plus the git commit for provenance);
resuming with different settings is refused, so cached cases never mix into a different experiment. Case files are
written atomically, so an interrupted run never leaves a half-written file behind for a later resume to trust.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Optional

from eval.fingerprint import config_fingerprint, provenance

MANIFEST_NAME = "run_manifest.json"
STATUS_NAME = "run_status.json"
# `fingerprint` (prompt versions, config and corpus hashes: eval/fingerprint.py) is part of the resume check.
MANIFEST_KEYS = ("experiment_id", "split", "repeats", "llm_mode", "seed", "limit", "budgets", "modes", "fingerprint")


class ResumeMismatchError(RuntimeError):
    """Raised when `--resume` targets a run directory recorded with different experiment settings."""


def case_file(cases_dir: Path, label: str, rep_idx: int, case_id: str) -> Path:
    return cases_dir / f"{label}__rep{rep_idx}__case_{case_id}.json"


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_completed_case(path: Path, case_id: str, mode: str, seed: Optional[int]) -> Optional[dict[str, Any]]:
    """The scored result stored at `path` if it belongs to this case, mode and seed; otherwise None (re-run it)."""
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    if record.get("case_id") != case_id or record.get("mode") != mode or record.get("seed") != seed:
        return None
    if "correct" not in record or "disposition" not in record:
        return None
    return record


def build_manifest(exp_config: dict[str, Any], **settings: Any) -> dict[str, Any]:
    manifest = {
        "experiment_id": str(exp_config.get("experiment_id", settings.get("experiment_id", ""))),
        "modes": list(exp_config.get("modes", [])),
        "budgets": exp_config.get("budgets"),
        "fingerprint": config_fingerprint(),
        **{k: settings[k] for k in ("split", "repeats", "llm_mode", "seed", "limit") if k in settings},
    }
    return {**{k: manifest.get(k) for k in MANIFEST_KEYS}, "provenance": provenance()}


def prepare_run_manifest(run_dir: Path, manifest: dict[str, Any], resume: bool) -> None:
    """Write the manifest for a fresh run; on resume, refuse if the stored one records different settings."""
    path = run_dir / MANIFEST_NAME
    if resume and path.is_file():
        stored = json.loads(path.read_text(encoding="utf-8"))
        diffs = sorted(k for k in MANIFEST_KEYS if stored.get(k) != manifest.get(k))
        if diffs:
            raise ResumeMismatchError(
                f"Cannot resume {run_dir}: settings differ from the original run for {diffs}. "
                "Start a new --run-id or rerun with the original settings."
            )
        return
    write_json_atomic(path, manifest)


def write_run_status(run_dir: Path, status: str, **detail: Any) -> None:
    payload = {"status": status, "updated_at": datetime.now(timezone.utc).isoformat(), **detail}
    write_json_atomic(run_dir / STATUS_NAME, payload)
