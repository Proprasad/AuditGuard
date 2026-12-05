"""
Every LLM prompt lives in a versioned YAML file under config/prompts/ (audit Wave 1, area 3), and its version must be
bumped whenever its text changes: `config/prompts/VERSIONS.lock` pins (version, content hash) per file.

To change a prompt: edit the YAML, bump `version`, then refresh the lock with
`python -c "from tests.test_prompt_versions import write_lock; write_lock()"`.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import yaml

PROMPTS = Path("config/prompts")
LOCK = PROMPTS / "VERSIONS.lock"


def _entry(path: Path) -> dict[str, str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    content = {k: v for k, v in data.items() if k != "version"}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {"version": str(data["version"]), "content_sha256": digest}


def current() -> dict[str, dict[str, str]]:
    return {p.name: _entry(p) for p in sorted(PROMPTS.glob("*.yaml"))}


def write_lock() -> None:
    LOCK.write_text(json.dumps(current(), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def test_every_prompt_change_bumps_its_version() -> None:
    locked = json.loads(LOCK.read_text(encoding="utf-8"))
    now = current()
    assert set(now) == set(locked), "prompt files added or removed: refresh VERSIONS.lock"
    for name, entry in now.items():
        old = locked[name]
        if entry["content_sha256"] != old["content_sha256"]:
            assert entry["version"] != old["version"], f"{name}: text changed without a version bump"
        assert entry == old, f"{name}: refresh VERSIONS.lock after bumping the version"


def test_no_inline_system_prompts_in_src() -> None:
    """System prompts come from config/prompts; code passes them, it does not spell them out."""
    pattern = re.compile(r'"role":\s*"system",\s*"content":\s*\(?\s*"')
    offenders = [str(p) for p in Path("src").rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    for name, marker in (("narrative", "AuditGuard, a Senior AML"), ("reflector", "Process Reflector")):
        hits = [str(p) for p in Path("src").rglob("*.py") if marker in p.read_text(encoding="utf-8")]
        assert hits == [], f"{name} prompt text still inline in {hits}"
