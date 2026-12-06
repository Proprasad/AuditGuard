"""
Configuration fingerprint recorded in every evaluation run's manifest, so a result can be tied to the exact
configuration that produced it (held-out runs need a frozen configuration; docs/preregistration.md).

* `fingerprint`: what changes the results: every prompt's version (config/prompts/VERSIONS.lock), the sha256 of
  config/models.yaml and of the regulatory corpus. It is part of the resume check: `--resume` refuses a run directory
  recorded under a different fingerprint, so cases from two configurations never mix.
* `provenance`: the git commit and whether tracked files had uncommitted changes. Recorded for the report, not part
  of the resume check (committing documentation mid-run must not block a resume).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess  # noqa: S404 - fixed git commands, no user input
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROMPT_LOCK = ROOT / "config" / "prompts" / "VERSIONS.lock"
MODELS_YAML = ROOT / "config" / "models.yaml"
CORPUS = ROOT / "data" / "regulatory_corpus" / "indian_aml_corpus.jsonl"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "missing"


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10, check=False)  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def config_fingerprint() -> dict[str, Any]:
    lock = json.loads(PROMPT_LOCK.read_text(encoding="utf-8")) if PROMPT_LOCK.is_file() else {}
    return {
        "prompt_versions": {name.removesuffix(".yaml"): entry.get("version") for name, entry in sorted(lock.items())},
        "models_yaml_sha256": _sha256(MODELS_YAML),
        "corpus_sha256": _sha256(CORPUS),
    }


def provenance() -> dict[str, Any]:
    return {
        "git_commit": _git("rev-parse", "HEAD") or "unknown",
        "git_tracked_changes": bool(_git("status", "--porcelain", "--untracked-files=no")),
    }
