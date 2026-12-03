"""
Published knowledge store for compliance-kb (RAG Phase 2).

One place decides where published knowledge lives, and every reader goes through it: the compliance-kb engine,
the verifier's citation catalog (`published_category_map`) and the `kb` CLI.

Store kinds (`retrieval.kb.store`, overridden by `AUDITGUARD_KB_STORE`):
  * `legacy_file` — the committed JSONL corpus, read directly (the pre-Phase-2 behaviour; still the default).
  * `qdrant`      — Qdrant. Each ingest writes an immutable collection `<collection_prefix><n>`; the alias
                    `retrieval.kb.alias` names the published one and is switched atomically after validation.
                    `QDRANT_URL` selects a server (Docker); otherwise `retrieval.kb.qdrant_location` is an embedded,
                    single-process store (a path) or `:memory:`.

`QdrantBackend` is the only code that touches the `qdrant_client` API; everything else talks to `VersionBackend`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Protocol

from src.config import get_policy
from src.core.canonical import utc_now

logger = logging.getLogger("auditguard.knowledge")
REPO_ROOT = Path(__file__).resolve().parents[2]
QDRANT_URL_ENV = "QDRANT_URL"
STORE_ENV = "AUDITGUARD_KB_STORE"
STORE_KINDS = ("legacy_file", "qdrant")

# (point id, named vectors, payload)
PointRecord = tuple[str, dict[str, list[float]], dict[str, Any]]


class KnowledgeBaseUnavailable(RuntimeError):
    """The knowledge base or retrieval backend cannot serve: infrastructure failure, never 'no evidence'."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class VersionBackend(Protocol):
    """Versioned collections plus one alias: the operations the knowledge base needs from a vector store."""

    def alias_target(self, alias: str) -> str | None: ...

    def list_versions(self, prefix: str) -> list[str]: ...

    def create_version(self, name: str, vector_sizes: dict[str, int]) -> None: ...

    def upsert(self, name: str, points: list[PointRecord]) -> None: ...

    def scroll(self, name: str, *, with_vectors: bool = False) -> list[PointRecord]: ...

    def count(self, name: str) -> int: ...

    def nearest(self, name: str, vector_name: str, vector: list[float], limit: int) -> list[tuple[str, float]]: ...

    def switch_alias(self, alias: str, new: str, old: str | None) -> None: ...

    def delete_version(self, name: str) -> None: ...


class QdrantBackend:
    """`VersionBackend` over `qdrant_client` (server, embedded path, or in-memory)."""

    def __init__(self, client: Any) -> None:
        from qdrant_client import models

        self._client = client
        self._models = models

    def alias_target(self, alias: str) -> str | None:
        for item in self._client.get_aliases().aliases:
            if item.alias_name == alias:
                return str(item.collection_name)
        return None

    def list_versions(self, prefix: str) -> list[str]:
        return sorted(c.name for c in self._client.get_collections().collections if c.name.startswith(prefix))

    def create_version(self, name: str, vector_sizes: dict[str, int]) -> None:
        m = self._models
        config = {k: m.VectorParams(size=size, distance=m.Distance.COSINE) for k, size in vector_sizes.items()}
        self._client.create_collection(collection_name=name, vectors_config=config)

    def upsert(self, name: str, points: list[PointRecord]) -> None:
        m = self._models
        for start in range(0, len(points), 256):
            chunk = points[start : start + 256]
            batch = [m.PointStruct(id=pid, vector=vec, payload=payload) for pid, vec, payload in chunk]
            self._client.upsert(collection_name=name, points=batch, wait=True)

    def scroll(self, name: str, *, with_vectors: bool = False) -> list[PointRecord]:
        out: list[PointRecord] = []
        offset: Any = None
        while True:
            points, offset = self._client.scroll(
                collection_name=name, limit=256, offset=offset, with_payload=True, with_vectors=with_vectors
            )
            out.extend((str(p.id), dict(p.vector or {}) if with_vectors else {}, dict(p.payload or {})) for p in points)
            if offset is None:
                return out

    def count(self, name: str) -> int:
        return int(self._client.count(collection_name=name, exact=True).count)

    def nearest(self, name: str, vector_name: str, vector: list[float], limit: int) -> list[tuple[str, float]]:
        res = self._client.query_points(collection_name=name, query=vector, using=vector_name, limit=limit)
        return [(str(p.id), float(p.score)) for p in res.points]

    def switch_alias(self, alias: str, new: str, old: str | None) -> None:
        m = self._models
        ops: list[Any] = []
        if old is not None:
            ops.append(m.DeleteAliasOperation(delete_alias=m.DeleteAlias(alias_name=alias)))
        ops.append(m.CreateAliasOperation(create_alias=m.CreateAlias(collection_name=new, alias_name=alias)))
        self._client.update_collection_aliases(change_aliases_operations=ops)

    def delete_version(self, name: str) -> None:
        self._client.delete_collection(collection_name=name)


_LOCK = threading.RLock()
_backend: VersionBackend | None = None
_catalog_cache: tuple[str, dict[str, str]] | None = None


def kb_policy() -> Any:
    return get_policy().retrieval.kb


def store_kind() -> str:
    kind = os.getenv(STORE_ENV) or kb_policy().store
    if kind not in STORE_KINDS:
        raise KnowledgeBaseUnavailable("KB_STORE_UNAVAILABLE", f"unknown knowledge store {kind!r} ({STORE_ENV})")
    return str(kind)


def repo_path(relative: str) -> Path:
    path = Path(relative)
    return path if path.is_absolute() else REPO_ROOT / path


def legacy_corpus_path() -> Path:
    return repo_path(kb_policy().legacy_corpus)


def audit_log_path() -> Path:
    return repo_path(kb_policy().audit_log)


def server_mode() -> bool:
    """True when a Qdrant server is configured (multi-process): no lazy bootstrap, `kb-init` publishes."""
    return bool(os.getenv(QDRANT_URL_ENV))


def _qdrant_errors() -> tuple[type[BaseException], ...]:
    errors: list[type[BaseException]] = [OSError, RuntimeError, ValueError, TimeoutError]
    try:
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

        errors += [ResponseHandlingException, UnexpectedResponse]
    except ImportError:
        pass
    return tuple(errors)


def _connect() -> VersionBackend:
    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:
        raise KnowledgeBaseUnavailable("KB_STORE_UNAVAILABLE", "qdrant-client is not installed") from exc
    url = os.getenv(QDRANT_URL_ENV)
    try:
        if url:
            client = QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY") or None, timeout=10)
        elif kb_policy().qdrant_location == ":memory:":
            client = QdrantClient(location=":memory:")
        else:
            location = repo_path(kb_policy().qdrant_location)
            location.mkdir(parents=True, exist_ok=True)
            client = QdrantClient(path=str(location))
    except _qdrant_errors() as exc:
        code = "KB_STORE_LOCKED" if "already accessed" in str(exc) else "KB_STORE_UNAVAILABLE"
        raise KnowledgeBaseUnavailable(code, f"{type(exc).__name__}: {exc}"[:300]) from exc
    return QdrantBackend(client)


def get_backend() -> VersionBackend:
    """The process-wide backend (one client per process: an embedded store allows only one)."""
    global _backend
    with _LOCK:
        if _backend is None:
            _backend = _connect()
        return _backend


def set_backend(backend: VersionBackend | None) -> None:
    """Install a backend (tests) or drop the cached one (`None`)."""
    global _backend, _catalog_cache
    with _LOCK:
        _backend = backend
        _catalog_cache = None


def clear_caches() -> None:
    """Forget the cached citation catalog (after a publish, or when tests switch corpora)."""
    global _catalog_cache
    with _LOCK:
        _catalog_cache = None


def call_backend(op: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Run one backend call; vector-store failures become `KB_STORE_UNAVAILABLE`."""
    try:
        return fn(*args, **kwargs)
    except KnowledgeBaseUnavailable:
        raise
    except _qdrant_errors() as exc:
        raise KnowledgeBaseUnavailable("KB_STORE_UNAVAILABLE", f"{op}: {type(exc).__name__}: {exc}"[:300]) from exc


def read_jsonl_passages(path: Path) -> list[dict[str, Any]]:
    """Parse a pre-chunked passage file (one JSON object per line); malformed → `KB_INDEX_INCONSISTENT`."""
    if not path.exists():
        raise KnowledgeBaseUnavailable("KB_NOT_INITIALISED", f"regulatory corpus not found: {path.name}")
    records: list[dict[str, Any]] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            raise KnowledgeBaseUnavailable("KB_INDEX_INCONSISTENT", f"{path.name} line {line_no}: {exc}") from exc
        if not isinstance(rec, dict) or not rec.get("passage_id") or "text" not in rec:
            raise KnowledgeBaseUnavailable(
                "KB_INDEX_INCONSISTENT", f"{path.name} line {line_no}: needs an object with passage_id and text"
            )
        records.append(rec)
    return records


def active_version() -> str | None:
    """Identifier of what is published now (`None` when nothing is), cheap enough to check on every search."""
    if store_kind() == "legacy_file":
        return f"legacy_file:{legacy_corpus_path()}"
    backend = get_backend()
    target = call_backend("alias lookup", backend.alias_target, kb_policy().alias)
    return None if target is None else str(target)


def today() -> str:
    return utc_now().date().isoformat()


def in_force(payload: dict[str, Any], on: str) -> bool:
    """Not past its source's `effective_to` (YYYY-MM-DD, inclusive) on date `on`."""
    until = str(payload.get("effective_to") or "")
    return not until or until >= on


def all_points(version: str) -> list[dict[str, Any]]:
    """Every point of a version (active, superseded, withdrawn, quarantined) in corpus order."""
    backend = get_backend()
    points = call_backend("scroll", backend.scroll, version)
    return sorted((p for _, _, p in points), key=lambda p: int(p.get("ordinal", 0)))


def published_points(version: str) -> list[dict[str, Any]]:
    """The points that are served: active and in force today."""
    on = today()
    return [p for p in all_points(version) if p.get("status") == "active" and in_force(p, on)]


def version_label() -> str:
    """Machine-independent name of what is published (shown to agents): the Qdrant version, or `legacy_file`."""
    version = active_version() or ""
    return "legacy_file" if version.startswith("legacy_file:") else version


def served_point_ids(version: str) -> dict[str, str]:
    """`{point id: chunk ID}` of the points that are served (active and in force today)."""
    on = today()
    backend = get_backend()
    points = call_backend("scroll", backend.scroll, version)
    return {pid: str(p["chunk_id"]) for pid, _, p in points if p.get("status") == "active" and in_force(p, on)}


def point_count(version: str) -> int:
    backend = get_backend()
    return int(call_backend("count", backend.count, version))


def point_vectors(version: str) -> dict[str, dict[str, list[float]]]:
    """`{point id: named vectors}` of a version (used to reuse embeddings of unchanged chunks)."""
    backend = get_backend()
    return {pid: vec for pid, vec, _ in call_backend("scroll", backend.scroll, version, with_vectors=True)}


def vector_fingerprint(version: str, name: str) -> str | None:
    """The model fingerprint stored with the version's `name` vectors (None when the version has none)."""
    for p in all_points(version):
        fingerprint = (p.get("vectors") or {}).get(name)
        return str(fingerprint) if fingerprint else None
    return None


def nearest(version: str, name: str, vector: list[float], limit: int) -> list[tuple[str, float]]:
    """The vector store's nearest points to `vector` in the named vector space."""
    backend = get_backend()
    return list(call_backend("query", backend.nearest, version, name, vector, limit))


def serving_key() -> str | None:
    """Changes whenever what is served can change: a new published version, or a new day (expiry dates)."""
    version = active_version()
    return None if version is None else f"{version}@{today()}"


_HISTORY_ERRORS = {
    "superseded": ("CLAUSE_SUPERSEDED", "replaced by a newer text"),
    "withdrawn": ("CLAUSE_WITHDRAWN", "withdrawn from the knowledge base"),
    "quarantined": ("CLAUSE_QUARANTINED", "withheld by the prompt-injection screen"),
    "expired": ("CLAUSE_EXPIRED", "past its source's effective_to date"),
}


def history_error(clause_id: str) -> dict[str, Any] | None:
    """Why a clause ID that is not served exists anyway (for audit): an error result, or None if it never existed.

    Never-served text (quarantined) is not returned; superseded, withdrawn and expired text is, under `record`.
    """
    if store_kind() != "qdrant":
        return None
    version = active_version()
    matches = [p for p in all_points(version) if p.get("chunk_id") == clause_id] if version else []
    if not matches:
        return None
    latest = matches[-1]
    status = str(latest.get("status"))
    if status == "active":
        status = "expired"
    code, why = _HISTORY_ERRORS.get(status, ("CLAUSE_NOT_FOUND", status))
    out: dict[str, Any] = {"status": "error", "error_code": code, "message": f"{clause_id}: {why}"}
    out["clause_id"] = clause_id
    if latest.get("superseded_by"):
        out["superseded_by"] = latest["superseded_by"]
    if status != "quarantined":
        out["record"] = latest.get("record", {})
    return out


def _legacy_sidecar(path: Path) -> dict[str, Any]:
    import yaml

    sidecar = path.with_name(path.name + ".meta.yaml")
    try:
        data = yaml.safe_load(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    except (OSError, yaml.YAMLError) as exc:
        raise KnowledgeBaseUnavailable("KB_INDEX_INCONSISTENT", f"{sidecar.name}: {exc}") from exc
    return data if isinstance(data, dict) else {}


def provenance(payload: dict[str, Any]) -> dict[str, str]:
    """Where a served passage comes from: document key and version, location, format and the text's hash."""
    record = payload.get("record") or {}
    return {
        "doc_id": str(payload.get("doc_key", "")),
        "doc_version": str(payload.get("doc_version", "")),
        "locator": str(payload.get("locator") or record.get("clause_number", "")),
        "source_format": str(payload.get("source_format", "")),
        "content_sha256": str(payload.get("content_sha256", "")),
    }


def _with_provenance(payload: dict[str, Any]) -> dict[str, Any]:
    return {**dict(payload["record"]), "_provenance": provenance(payload)}


def load_published_records() -> tuple[str, list[dict[str, Any]]]:
    """(version, served passage records in corpus order, each with `_provenance`). Nothing published →
    `KB_NOT_INITIALISED`. Both stores give the same provenance for the same passage."""
    if store_kind() == "legacy_file":
        path = legacy_corpus_path()
        meta = _legacy_sidecar(path)
        records = read_jsonl_passages(path)
        payloads = [
            {
                "record": r,
                "doc_key": meta.get("doc_key", ""),
                "doc_version": meta.get("version", ""),
                "source_format": "jsonl_passages",
                "content_sha256": hashlib.sha256(str(r.get("text", "")).encode("utf-8")).hexdigest(),
            }
            for r in records
        ]
        return f"legacy_file:{path}", [_with_provenance(p) for p in payloads]
    version = active_version()
    if version is None and not server_mode():
        from src.knowledge.ingest import ingest

        logger.info("knowledge base: nothing published in the embedded store; bootstrapping from sources")
        ingest(trigger="bootstrap")
        version = active_version()
    if version is None:
        raise KnowledgeBaseUnavailable(
            "KB_NOT_INITIALISED", f"no published knowledge (alias {kb_policy().alias!r}); run `kb ingest`"
        )
    return version, [_with_provenance(p) for p in published_points(version)]


def published_category_map() -> dict[str, str]:
    """`{clause_id: category}` of the published, active passages: the verifier's citation catalog.

    Fails closed: when nothing can be read, the map is empty, so every citation fails `citations_exist`.
    """
    global _catalog_cache
    try:
        version = active_version()
        key = serving_key()
        if version is None or key is None:
            return {}
        with _LOCK:
            if _catalog_cache is not None and _catalog_cache[0] == key:
                return dict(_catalog_cache[1])
        if store_kind() == "legacy_file":
            path = legacy_corpus_path()
            records = read_jsonl_passages(path) if path.exists() else []
        else:
            records = [dict(p["record"]) for p in published_points(version)]
    except KnowledgeBaseUnavailable as exc:
        logger.error("citation catalog unavailable (citations will fail closed): %s", exc)
        return {}
    mapping = {str(r["passage_id"]): str(r.get("category", "")) for r in records}
    with _LOCK:
        _catalog_cache = (key, mapping)
    return dict(mapping)


def pending_sources() -> list[str]:
    """Sidecars in the source folders whose document has not been placed next to them yet."""
    suffix = ".meta.yaml"
    pending: list[str] = []
    for rel in kb_policy().source_dirs:
        root = repo_path(rel)
        if not root.is_dir():
            continue
        names = [p.name[: -len(suffix)] for p in root.glob(f"*{suffix}")]
        pending += sorted(name for name in names if not (root / name).exists())
    return pending


def status() -> dict[str, Any]:
    """What is configured and published (for `kb status`), and which sources still wait for their file."""
    kind = store_kind()
    out: dict[str, Any] = {"store": kind, "pending_sources": pending_sources()}
    if kind == "legacy_file":
        path = legacy_corpus_path()
        passages = len(read_jsonl_passages(path)) if path.exists() else 0
        out.update(path=str(path), exists=path.exists(), passages=passages)
        return out
    backend = get_backend()
    cfg = kb_policy()
    version = active_version()
    payloads = published_points(version) if version else []
    statuses: dict[str, int] = {}
    for p in all_points(version) if version else []:
        statuses[str(p.get("status"))] = statuses.get(str(p.get("status")), 0) + 1
    out.update(
        points_by_status=statuses,
        location=os.getenv(QDRANT_URL_ENV) or cfg.qdrant_location,
        alias=cfg.alias,
        published_version=version,
        versions=call_backend("list collections", backend.list_versions, cfg.collection_prefix),
        active_chunks=len(payloads),
        documents=sorted({str(p.get("doc_key")) for p in payloads}),
    )
    return out
