"""
Knowledge-base lifecycle (RAG Phase 4): revisions, withdrawal, history, rollback, garbage collection, writer lock.

`reconcile()` turns this run's chunks plus the published version's points into the next version:
  * unchanged chunk (same ID, same text) → kept as is;
  * generated `KB-` ID whose text changed → the new text gets a new ID `<base>-R<n>`, and the old point becomes
    `superseded` with `superseded_by` (so one `KB-` ID always means one text); text identical to an older revision
    reactivates that revision's ID;
  * author-managed ID (`jsonl_passages`, e.g. the legacy corpus) whose text changed → the ID keeps pointing at the
    new text; the old text stays as a `superseded` history point;
  * chunk no longer produced, or its document removed or marked `withdrawn` → `withdrawn`.
Superseded and withdrawn points stay in every later version (never served, never citable, readable for audit).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from src.core.canonical import utc_now
from src.knowledge import store
from src.knowledge.store import KnowledgeBaseUnavailable

AUTHOR_MANAGED_FORMATS = frozenset({"jsonl_passages"})
_REVISION = re.compile(r"^(?P<base>KB-.+)-R(?P<n>[0-9]+)$")
LOCK_STALE_SECONDS = 3600


def split_revision(chunk_id: str) -> tuple[str, int]:
    """(`base ID`, revision): `KB-X-P38-01-R3` → (`KB-X-P38-01`, 3); a first version is revision 1."""
    match = _REVISION.match(chunk_id)
    return (match.group("base"), int(match.group("n"))) if match else (chunk_id, 1)


def _key(p: dict[str, Any]) -> tuple[str, str]:
    return str(p["chunk_id"]), str(p["content_sha256"])


def _rename(payload: dict[str, Any], chunk_id: str) -> None:
    """Change a chunk's ID everywhere it is stored (the served record carries it as `passage_id`)."""
    payload["chunk_id"] = chunk_id
    payload["record"] = {**payload.get("record", {}), "passage_id": chunk_id}


def _revise(new: dict[str, Any], history: list[dict[str, Any]], changes: dict[str, list[Any]]) -> None:
    """Give a generated chunk its ID for this version, based on every earlier point with the same base ID."""
    base = str(new["chunk_id"])
    same_text = [h for h in history if h["content_sha256"] == new["content_sha256"]]
    if same_text:
        _rename(new, str(same_text[0]["chunk_id"]))
        if not any(h.get("status") == "active" and _key(h) == _key(new) for h in history):
            changes["reactivated"].append(new["chunk_id"])
        return
    if history:
        _rename(new, f"{base}-R{max(split_revision(str(h['chunk_id']))[1] for h in history) + 1}")
        changes["revised"].append(new["chunk_id"])
    else:
        changes["added"].append(base)


def _carry(old: dict[str, Any], status: str, superseded_by: str = "") -> dict[str, Any]:
    out = {**old, "status": status}
    if superseded_by:
        out["superseded_by"] = superseded_by
    return out


def reconcile(
    new_payloads: list[dict[str, Any]], previous: list[dict[str, Any]], withdrawn_docs: set[str]
) -> tuple[list[dict[str, Any]], dict[str, list[Any]]]:
    """(payloads of the next version in order, per-kind change lists). See the module docstring for the rules."""
    changes: dict[str, list[Any]] = {k: [] for k in ("added", "revised", "reactivated", "rewritten", "withdrawn")}
    generated_history: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for old in previous:
        if old.get("source_format") not in AUTHOR_MANAGED_FORMATS:
            base = split_revision(str(old["chunk_id"]))[0]
            generated_history.setdefault((str(old["doc_key"]), base), []).append(old)
    final: list[dict[str, Any]] = []
    for new in new_payloads:
        if new.get("source_format") in AUTHOR_MANAGED_FORMATS:
            if any(o["chunk_id"] == new["chunk_id"] and _key(o) != _key(new) for o in previous) and not any(
                _key(o) == _key(new) for o in previous
            ):
                changes["rewritten"].append(new["chunk_id"])
        else:
            _revise(new, generated_history.get((str(new["doc_key"]), str(new["chunk_id"])), []), changes)
        final.append(new)
    produced = {_key(p) for p in final}
    active_ids = {str(p["chunk_id"]) for p in final}
    replaced_by: dict[tuple[str, str], str] = {}
    for p in final:
        base = split_revision(str(p["chunk_id"]))[0] if p.get("source_format") not in AUTHOR_MANAGED_FORMATS else ""
        for old in generated_history.get((str(p["doc_key"]), base), []) if base else []:
            if _key(old) != _key(p):
                replaced_by[_key(old)] = str(p["chunk_id"])
    for old in previous:
        if _key(old) in produced:
            continue
        status = str(old.get("status", "active"))
        if status in ("superseded", "withdrawn", "quarantined"):
            final.append(dict(old))
        elif old.get("source_format") in AUTHOR_MANAGED_FORMATS and old["chunk_id"] in active_ids:
            final.append(_carry(old, "superseded", str(old["chunk_id"])))
        elif _key(old) in replaced_by and str(old.get("doc_key")) not in withdrawn_docs:
            final.append(_carry(old, "superseded", replaced_by[_key(old)]))
        else:
            final.append(_carry(old, "withdrawn"))
            changes["withdrawn"].append(old["chunk_id"])
    for ordinal, p in enumerate(final):
        p["ordinal"] = ordinal
    return final, changes


def canonical_state(payloads: list[dict[str, Any]]) -> list[str]:
    """What a version contains, for 'did anything change?': every payload field except its position.

    Metadata-only edits (a new `effective_to`, category or title in a sidecar) therefore publish a new version.
    """
    return sorted(json.dumps({k: v for k, v in p.items() if k != "ordinal"}, sort_keys=True) for p in payloads)


def lock_path() -> Path:
    return store.audit_log_path().parent / "ingest.lock"


@contextmanager
def writer_lock() -> Iterator[None]:
    """One writer at a time (ingest, rollback, gc). A lock older than an hour is treated as abandoned."""
    path = lock_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            age = time.time() - path.stat().st_mtime
            if age < LOCK_STALE_SECONDS:
                raise KnowledgeBaseUnavailable(
                    "KB_INGEST_LOCKED", f"another writer holds {path} ({int(age)}s old); retry when it finishes"
                ) from None
            path.unlink(missing_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError as exc:
        raise KnowledgeBaseUnavailable("KB_INGEST_LOCKED", f"cannot take {path}: {exc}") from exc
    try:
        os.write(fd, f"{os.getpid()} {utc_now().isoformat()}\n".encode())
        yield
    finally:
        os.close(fd)
        path.unlink(missing_ok=True)


def _version_number(name: str, prefix: str) -> int:
    tail = name[len(prefix) :]
    return int(tail) if name.startswith(prefix) and tail.isdigit() else -1


def versions() -> list[str]:
    """Version collections, oldest first."""
    prefix = store.kb_policy().collection_prefix
    backend = store.get_backend()
    names = store.call_backend("list collections", backend.list_versions, prefix)
    return sorted((n for n in names if _version_number(n, prefix) >= 0), key=lambda n: _version_number(n, prefix))


def gc(keep: int) -> list[str]:
    """Delete all but the newest `keep` versions (the published one is always kept). Returns the deleted names."""
    active = store.active_version()
    names = versions()
    doomed = [n for n in names[: max(0, len(names) - keep)] if n != active]
    backend = store.get_backend()
    for name in doomed:
        store.call_backend("delete collection", backend.delete_version, name)
    return doomed


def rollback(to: str | None = None) -> dict[str, Any]:
    """Point the alias at `to`, or at the newest version older than the published one."""
    cfg = store.kb_policy()
    active = store.active_version()
    names = versions()
    if to is None:
        current = _version_number(active or "", cfg.collection_prefix)
        older = [n for n in names if _version_number(n, cfg.collection_prefix) < current]
        if not older:
            raise KnowledgeBaseUnavailable("KB_NO_ROLLBACK_TARGET", f"no version older than {active!r} is kept")
        to = older[-1]
    if to not in names:
        raise KnowledgeBaseUnavailable("KB_NO_ROLLBACK_TARGET", f"version {to!r} does not exist (kept: {names})")
    if to == active:
        raise KnowledgeBaseUnavailable("KB_NO_ROLLBACK_TARGET", f"{to!r} is already published")
    backend = store.get_backend()
    if not store.published_points(to):
        raise KnowledgeBaseUnavailable("KB_EMPTY", f"{to!r} has no servable passages")
    if store.active_version() != active:
        raise KnowledgeBaseUnavailable("KB_CONCURRENT_PUBLISH", "the alias moved during the rollback")
    store.call_backend("switch alias", backend.switch_alias, cfg.alias, to, active)
    store.clear_caches()
    return {"action": "rollback", "status": "published", "version": to, "previous_version": active}
