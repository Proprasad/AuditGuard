"""
Knowledge ingestion for compliance-kb (RAG Phases 2-3).

`ingest()` discovers sources, validates each sidecar, turns every source into chunk payloads, writes them into a
new immutable version collection, validates it, and only then moves the alias (compare-and-swap). A failed or
rejected run leaves the published version untouched. Each run appends one line to the audit log.

A source is a file plus a sidecar `<file>.meta.yaml`. Formats: `jsonl_passages` (pre-chunked JSONL whose records
keep their own `passage_id`; the committed legacy corpus is migrated this way, with zero change to retrieval
output) and the document formats of `extract.py` (txt, md, csv, json, html, xml, pdf, docx, xlsx, pptx), which are
extracted, chunked by clause (`chunking.py`) and given `KB-...` citation IDs. Every chunk is screened for prompt
injection; a flagged chunk is quarantined (stored, never served) unless a person exempted it in the sidecar.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import logging
import math
from pathlib import Path
import re
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError
import yaml

from src.core.canonical import utc_now
from src.core.verifier_patterns import CITATION_FORMAT, CLAUSE_ID_PREFIXES, REF_PATTERN
from src.guardrails.guardrails import matched_injection_patterns
from src.knowledge import store
from src.knowledge.chunking import Chunk, assign_ids, chunk_blocks
from src.knowledge.extract import TEXT_FORMATS, Limits, SourceError, extract
from src.knowledge import lifecycle
from src.knowledge.lifecycle import canonical_state, reconcile, writer_lock
from src.knowledge.store import KnowledgeBaseUnavailable, PointRecord

__all__ = ["SourceError", "SourceSidecar", "gc_versions", "ingest", "rollback_published", "validate_published"]

logger = logging.getLogger("auditguard.knowledge.ingest")
SIDECAR_SUFFIX = ".meta.yaml"
PIPELINE_VERSION = "kb-ingest-5"
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
KEEP_VERSIONS = 3
POINT_NAMESPACE = uuid.UUID("5b7f1c2e-6d0a-4c33-9a51-3f7e2b8d4c10")
DOC_KEY_RE = re.compile(r"^[A-Z0-9]{2,40}$")
LSA_VECTOR = "lsa"
NEURAL_VECTOR = "bge"  # src/mcp_servers/neural_retrieval.VECTOR_NAME
SELF_TEST_SAMPLES = 5
SourceFormat = Literal["jsonl_passages", "txt", "md", "csv", "json", "html", "xml", "pdf", "docx", "xlsx", "pptx"]


class SourceSidecar(BaseModel):
    """Metadata committed next to a knowledge source (the source file itself may be git-ignored)."""

    model_config = ConfigDict(extra="forbid")
    doc_key: str
    format: SourceFormat
    title: str
    source_type: Literal["regulatory", "internal", "mixed"]
    authority: str = ""
    source_url: str = ""
    retrieved_on: str = ""
    effective_from: str = ""
    effective_to: str = ""
    version: str = ""
    sha256: str = ""
    # Verifier category of every chunk (must be a typology category); `section_categories` maps a regex, searched
    # in "<heading path> › <clause>", to a category and wins over the default. Unmatched chunks get "" (fail closed).
    category: str = ""
    section_categories: dict[str, str] = Field(default_factory=dict)
    # Screening overrides, both recorded in the ingest report: a whole team-authored source (internal or mixed
    # only) may quote attack phrases; individual chunks a person reviewed may be listed by ID for any source.
    allow_injection_phrases: bool = False
    screening_exemptions: list[str] = Field(default_factory=list)
    # True withdraws every passage of the source (kept for audit, never served); removing the file does the same.
    withdrawn: bool = False
    notes: str = ""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def source_roots() -> list[Path]:
    """Directories sources may resolve into: the configured source dirs and the legacy corpus's folder."""
    cfg = store.kb_policy()
    return [store.repo_path(rel).resolve() for rel in cfg.source_dirs] + [store.legacy_corpus_path().resolve().parent]


def _check_path(path: Path) -> Path:
    """A source must be a regular file inside a configured root: never a symlink, never under `eval/` (held-out)."""
    if path.is_symlink():
        raise SourceError("PATH_OUTSIDE_ROOT", f"{path.name}: symlinks are not ingested")
    resolved = path.resolve()
    if resolved.is_relative_to((store.REPO_ROOT / "eval").resolve()) or not any(
        resolved.is_relative_to(r) for r in source_roots()
    ):
        raise SourceError("PATH_OUTSIDE_ROOT", f"{path}: outside the configured source roots")
    if not resolved.is_file():
        raise SourceError("SOURCE_MISSING", f"{path}: not found")
    return resolved


def discover() -> tuple[list[Path], list[dict[str, str]]]:
    """Candidate source files (legacy corpus first, then `source_dirs`) and per-file discovery errors."""
    cfg = store.kb_policy()
    found: list[Path] = [store.legacy_corpus_path()]
    errors: list[dict[str, str]] = []
    for rel in cfg.source_dirs:
        root = store.repo_path(rel)
        if not root.is_dir():
            continue
        for path in sorted(p for p in root.iterdir() if p.is_file() and not p.name.startswith(".")):
            if path.name.endswith(SIDECAR_SUFFIX) or path.name.lower() == "readme.md":
                continue
            if not path.with_name(path.name + SIDECAR_SUFFIX).exists():
                errors.append({"source": path.name, "code": "MISSING_METADATA", "message": "no sidecar"})
                continue
            found.append(path)
    return found, errors


def _typology_categories() -> frozenset[str]:
    from src.typology_registry import typology_registry

    return typology_registry.all_typology_categories()


def _check_sidecar_rules(name: str, meta: SourceSidecar) -> None:
    if not DOC_KEY_RE.match(meta.doc_key):
        raise SourceError("INVALID_METADATA", f"{name}: doc_key must match {DOC_KEY_RE.pattern}")
    if meta.source_type == "mixed" and meta.format != "jsonl_passages":
        raise SourceError("INVALID_METADATA", f"{name}: source_type mixed is only for pre-chunked passage corpora")
    if meta.allow_injection_phrases and meta.source_type == "regulatory":
        raise SourceError(
            "INVALID_METADATA",
            f"{name}: allow_injection_phrases is not accepted for regulatory sources; list reviewed chunk IDs in "
            "screening_exemptions instead",
        )
    for label, value in (("effective_from", meta.effective_from), ("effective_to", meta.effective_to)):
        if value and not DATE_RE.match(value):
            raise SourceError("INVALID_METADATA", f"{name}: {label} must be YYYY-MM-DD")
    if meta.format == "jsonl_passages":
        return
    known = _typology_categories()
    unknown = sorted({meta.category, *meta.section_categories.values()} - known - {""})
    if unknown:
        raise SourceError("INVALID_METADATA", f"{name}: categories outside the typology set: {unknown}")
    for pattern in meta.section_categories:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise SourceError("INVALID_METADATA", f"{name}: section_categories pattern {pattern!r}: {exc}") from exc


def load_sidecar(path: Path) -> SourceSidecar:
    sidecar = path.with_name(path.name + SIDECAR_SUFFIX)
    if not sidecar.exists():
        raise SourceError("MISSING_METADATA", f"{path.name}: missing {sidecar.name}")
    try:
        raw = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
        meta = SourceSidecar.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        code = "UNSUPPORTED_FORMAT" if "format" in str(exc) else "INVALID_METADATA"
        raise SourceError(code, f"{sidecar.name}: {exc}"[:400]) from exc
    _check_sidecar_rules(sidecar.name, meta)
    return meta


def citation_id_problem(chunk_id: str) -> str:
    """Why `chunk_id` cannot be cited (empty string when it passes every verifier ID rule)."""
    if not CITATION_FORMAT.match(chunk_id):
        return "does not match CITATION_FORMAT"
    if not chunk_id.startswith(CLAUSE_ID_PREFIXES):
        return "prefix not in CLAUSE_ID_PREFIXES"
    if not REF_PATTERN.fullmatch(chunk_id):
        return "not fully matched by REF_PATTERN (prose mentions would escape the registry check)"
    return ""


def _payload(meta: SourceSidecar, doc_sha: str, record: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    cid = str(record["passage_id"])
    problem = citation_id_problem(cid)
    if problem:
        raise SourceError("INVALID_CHUNK_ID", f"{meta.doc_key}: {cid} {problem}")
    flagged: set[str] = set()
    for field in ("text", "doc_title", "clause_number"):
        flagged.update(matched_injection_patterns(str(record.get(field, "")), external=True))
    by_source, by_id = meta.allow_injection_phrases, cid in meta.screening_exemptions
    exempt = by_source or by_id
    screening: dict[str, Any] = {}
    if flagged:
        exempted_id = cid if by_id and not by_source else ""
        screening = {"patterns": len(flagged), "exempted": exempt, "exempted_id": exempted_id}
    return {
        "chunk_id": cid,
        "doc_key": meta.doc_key,
        "doc_sha256": doc_sha,
        "doc_version": meta.version,
        "source_format": meta.format,
        "content_sha256": _sha256(str(record.get("text", "")).encode("utf-8")),
        "category": str(record.get("category", "")),
        "source_type": str(record.get("source_type", "regulatory")),
        "status": "quarantined" if flagged and not exempt else "active",
        "screening": screening,
        "effective_to": meta.effective_to,
        "pipeline": PIPELINE_VERSION,
        **extra,
        "record": record,
    }


def _passage_payloads(path: Path, meta: SourceSidecar, doc_sha: str) -> list[dict[str, Any]]:
    try:
        records = store.read_jsonl_passages(path)
    except KnowledgeBaseUnavailable as exc:
        raise SourceError(exc.code, str(exc)) from exc
    return [_payload(meta, doc_sha, rec, {}) for rec in records]


def _category(meta: SourceSidecar, chunk: Chunk) -> str:
    where = " › ".join([*chunk.heading_path, chunk.clause])
    for pattern, category in meta.section_categories.items():
        if re.search(pattern, where, re.IGNORECASE):
            return category
    return meta.category


def _document_payloads(path: Path, data: bytes, meta: SourceSidecar, doc_sha: str) -> list[dict[str, Any]]:
    """Extract → chunk → `KB-` IDs → passage records shaped like the legacy corpus (so serving is unchanged)."""
    cfg = store.kb_policy()
    blocks = extract(path, data, meta.format, Limits.from_policy(cfg))
    chunks = assign_ids(
        chunk_blocks(
            blocks, target=cfg.chunk_target_words, max_words=cfg.chunk_max_words, min_words=cfg.chunk_min_words,
            tables=cfg.table_mode,
        ),
        meta.doc_key,
    )
    payloads: list[dict[str, Any]] = []
    for chunk in chunks:
        record = {
            "passage_id": chunk.chunk_id,
            "source_type": meta.source_type,
            "doc_title": meta.title,
            "clause_number": chunk.clause or (chunk.heading_path[-1] if chunk.heading_path else chunk.locator),
            "effective_date": meta.effective_from,
            "retrieval_date": meta.retrieved_on,
            "source_url": meta.source_url,
            "category": _category(meta, chunk),
            "human_verified": False,
            "text": chunk.text,
        }
        locator = " › ".join([*chunk.heading_path, chunk.locator])
        payloads.append(_payload(meta, doc_sha, record, {"locator": locator, "chunk_kind": chunk.kind}))
    return payloads


def build_source(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(document summary, chunk payloads) for one source file."""
    resolved = _check_path(path)
    meta = load_sidecar(resolved)
    if meta.withdrawn:
        return {"doc_key": meta.doc_key, "source": path.name, "format": meta.format, "withdrawn": True, "chunks": 0}, []
    data = resolved.read_bytes()
    doc_sha = _sha256(data.replace(b"\r\n", b"\n") if meta.format in TEXT_FORMATS else data)
    if meta.sha256 and meta.sha256.lower() != doc_sha:
        raise SourceError("SOURCE_HASH_MISMATCH", f"{path.name}: sha256 {doc_sha} != sidecar {meta.sha256}")
    if meta.format == "jsonl_passages":
        payloads = _passage_payloads(resolved, meta, doc_sha)
    else:
        payloads = _document_payloads(resolved, data, meta, doc_sha)
    summary = {
        "doc_key": meta.doc_key,
        "source": path.name,
        "format": meta.format,
        "chunks": len(payloads),
        "quarantined": [p["chunk_id"] for p in payloads if p["status"] == "quarantined"],
        "screening_exempted": [p["chunk_id"] for p in payloads if p["screening"].get("exempted")],
        "uncategorised": sum(1 for p in payloads if not p["category"]),
        "doc_sha256": doc_sha,
    }
    return summary, payloads


def _lsa_vectors(payloads: list[dict[str, Any]]) -> list[list[float]]:
    """The builtin dense projection of this version (fitted on the version's own chunks, so it is immutable)."""
    from src.mcp_servers.compliance_kb import HybridRegulatoryIndex, clauses_from_records

    index = HybridRegulatoryIndex(clauses_from_records([p["record"] for p in payloads]))
    return [[float(x) for x in row] for row in index.doc_dense_matrix]


def point_id(chunk_id: str, content_sha256: str = "") -> str:
    """Stable point ID of one (chunk ID, text) pair: history points of an author-managed ID do not collide."""
    return str(uuid.uuid5(POINT_NAMESPACE, f"{chunk_id}#{content_sha256}" if content_sha256 else chunk_id))


def collect(paths: list[Path]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    """Build every source; returns (documents, ordered payloads, errors). Duplicate IDs or doc keys are errors."""
    documents: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    seen_docs: dict[str, str] = {}
    seen_bytes: dict[str, str] = {}
    for path in paths:
        try:
            doc, chunks = build_source(path)
            first = seen_bytes.get(str(doc.get("doc_sha256", "")))
            if first is not None:  # the same file under a second sidecar: report it, index it once
                documents.append({**doc, "chunks": 0, "duplicate_of": first})
                continue
            if doc["doc_key"] in seen_docs:
                raise SourceError("DUPLICATE_DOC_KEY", f"{path.name}: doc_key also used by {seen_docs[doc['doc_key']]}")
            clash = sorted({c["chunk_id"] for c in chunks} & seen_ids)
            if clash:
                raise SourceError("DUPLICATE_CHUNK_ID", f"{path.name}: {clash[:5]}")
        except SourceError as exc:
            errors.append({"source": path.name, "code": exc.code, "message": str(exc)[:400]})
            continue
        seen_docs[doc["doc_key"]] = path.name
        if doc.get("doc_sha256"):
            seen_bytes[str(doc["doc_sha256"])] = str(doc["doc_key"])
        seen_ids.update(c["chunk_id"] for c in chunks)
        for chunk in chunks:
            chunk["ordinal"] = len(payloads)
            payloads.append(chunk)
        documents.append(doc)
    return documents, payloads, errors


def category_warnings(payloads: list[dict[str, Any]]) -> list[str]:
    """Categories the verifier cannot treat as relevant (citations of them fail `citations_relevant` by design)."""
    from src.typology_registry import typology_registry

    known = typology_registry.all_typology_categories()
    unknown = sorted({str(p["category"]) for p in payloads} - known)
    return [f"category {c!r} is outside the typology categories" for c in unknown]


def validate_version(name: str, payloads: list[dict[str, Any]], dims: dict[str, int]) -> list[str]:
    """Problems found by reading the written version back (empty list = publishable)."""
    backend = store.get_backend()
    problems: list[str] = []
    stored = store.call_backend("scroll", backend.scroll, name, with_vectors=True)
    if len(stored) != len(payloads) or store.call_backend("count", backend.count, name) != len(payloads):
        problems.append(f"point count {len(stored)} != chunk count {len(payloads)}")
    want = {point_id(p["chunk_id"], p["content_sha256"]): p["content_sha256"] for p in payloads}
    active = [str(p["chunk_id"]) for p in payloads if p.get("status") == "active"]
    if len(active) != len(set(active)):
        problems.append("a chunk ID is active more than once")
    got = {pid: str(pl.get("content_sha256")) for pid, _, pl in stored}
    if got != want:
        problems.append("stored chunk ids or content hashes differ from the ingested chunks")
    tampered = [
        str(pl.get("chunk_id"))
        for _, _, pl in stored
        if _sha256(str((pl.get("record") or {}).get("text", "")).encode("utf-8")) != pl.get("content_sha256")
    ]
    if tampered:
        problems.append(f"content_sha256 does not match the passage text: {tampered[:5]}")
    problems += _vector_problems(name, stored, dims)
    return problems


def _vector_problems(name: str, stored: list[PointRecord], dims: dict[str, int]) -> list[str]:
    """Every point has every declared vector at the declared size; neural vectors are unit length; self-test."""
    backend = store.get_backend()
    problems: list[str] = []
    for vector_name, dim in dims.items():
        for pid, vectors, _ in stored:
            vec = vectors.get(vector_name) or []
            bad_norm = vector_name == NEURAL_VECTOR and abs(math.fsum(x * x for x in vec) - 1.0) > 1e-3
            if len(vec) != dim or any(x != x for x in vec) or bad_norm:
                problems.append(f"point {pid}: bad {vector_name} vector")
                break
        step = max(1, len(stored) // SELF_TEST_SAMPLES)
        for pid, vectors, _ in stored[::step][:SELF_TEST_SAMPLES]:
            query = list(vectors.get(vector_name) or [])
            hits = store.call_backend("query", backend.nearest, name, vector_name, query, 3) if query else []
            if pid not in [h for h, _ in hits]:
                problems.append(f"self-test ({vector_name}): point {pid} is not among its own nearest neighbours")
    return problems


def _write_audit(report: dict[str, Any]) -> None:
    path = store.audit_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(report, sort_keys=True) + "\n")
    except OSError as exc:
        logger.error("could not append to the ingestion audit log %s: %s", path, exc)


def _next_version_name(prefix: str) -> str:
    backend = store.get_backend()
    numbers = [
        int(n[len(prefix) :])
        for n in store.call_backend("list collections", backend.list_versions, prefix)
        if n[len(prefix) :].isdigit()
    ]
    return f"{prefix}{max(numbers, default=0) + 1}"


def _neural_active() -> bool:
    from src.mcp_servers.neural_retrieval import active_backend

    return active_backend() == "neural"


def expected_vectors() -> dict[str, str]:
    """Fingerprints of the vectors this run writes besides `lsa`: `{"bge": model}` with the neural backend."""
    if not _neural_active():
        return {}
    from src.mcp_servers.neural_retrieval import NeuralBackendUnavailable, get_models

    try:
        return {NEURAL_VECTOR: get_models()[0].fingerprint}
    except NeuralBackendUnavailable as exc:
        raise KnowledgeBaseUnavailable("KB_BACKEND_UNAVAILABLE", str(exc)) from exc


def _neural_vectors(
    payloads: list[dict[str, Any]], ids: list[str], base: str | None, force: bool, report: dict[str, Any]
) -> list[list[float]]:
    from src.mcp_servers.neural_retrieval import NeuralBackendUnavailable, embed_payloads

    previous = store.point_vectors(base) if base and not force else {}
    previous_fp = store.vector_fingerprint(base, NEURAL_VECTOR) if base else None
    try:
        vectors, fingerprint, encoded = embed_payloads(payloads, ids, previous, previous_fp, reuse=not force)
    except NeuralBackendUnavailable as exc:
        raise KnowledgeBaseUnavailable("KB_BACKEND_UNAVAILABLE", str(exc)) from exc
    except (RuntimeError, ValueError, OSError) as exc:  # the model failed while encoding
        raise KnowledgeBaseUnavailable("KB_BACKEND_UNAVAILABLE", f"embedding failed: {exc}"[:300]) from exc
    report["embedding"] = {"model": fingerprint, "encoded": encoded, "reused": len(payloads) - encoded}
    return vectors


def _publish(payloads: list[dict[str, Any]], base: str | None, report: dict[str, Any], *, force: bool = False) -> None:
    """Write a new version, validate it, then compare-and-swap the alias; on any failure delete the new version."""
    cfg = store.kb_policy()
    backend = store.get_backend()
    ids = [point_id(p["chunk_id"], p["content_sha256"]) for p in payloads]
    named: dict[str, list[list[float]]] = {LSA_VECTOR: _lsa_vectors(payloads)}
    if NEURAL_VECTOR in expected_vectors():
        named[NEURAL_VECTOR] = _neural_vectors(payloads, ids, base, force, report)
    dims = {k: len(v[0]) for k, v in named.items()}
    name = _next_version_name(cfg.collection_prefix)
    store.call_backend("create collection", backend.create_version, name, dims)
    try:
        points: list[PointRecord] = [
            (pid, {k: named[k][i] for k in named}, p) for i, (pid, p) in enumerate(zip(ids, payloads, strict=True))
        ]
        store.call_backend("upsert", backend.upsert, name, points)
        problems = validate_version(name, payloads, dims)
        if problems:
            raise KnowledgeBaseUnavailable("KB_INDEX_INCONSISTENT", "; ".join(problems)[:500])
        if store.active_version() != base:
            raise KnowledgeBaseUnavailable("KB_CONCURRENT_PUBLISH", "the alias moved while this run was writing")
        store.call_backend("switch alias", backend.switch_alias, cfg.alias, name, base)
    except KnowledgeBaseUnavailable:
        store.call_backend("delete collection", backend.delete_version, name)
        raise
    report.update(status="published", version=name, previous_version=base)


def _requarantine_renamed(payloads: list[dict[str, Any]]) -> list[str]:
    """An exemption granted to one chunk ID does not cover new text that reconcile gave a new ID."""
    renamed = []
    for p in payloads:
        screening = p.get("screening") or {}
        if p.get("status") == "active" and screening.get("exempted_id") and screening["exempted_id"] != p["chunk_id"]:
            p["status"], p["screening"] = "quarantined", {**screening, "exempted": False}
            renamed.append(str(p["chunk_id"]))
    return renamed


def _run(report: dict[str, Any], *, force: bool = False) -> None:
    paths, discovery_errors = discover()
    documents, payloads, errors = collect(paths)
    all_errors = discovery_errors + errors
    warnings = category_warnings(payloads) + [
        f"{d['doc_key']}: {d['uncategorised']} chunk(s) without a category (citations of them fail closed)"
        for d in documents
        if d.get("uncategorised")
    ]
    warnings += [
        f"{d['source']}: same bytes as {d['duplicate_of']}; indexed once" for d in documents if d.get("duplicate_of")
    ]
    report.update(documents=documents, errors=all_errors, warnings=warnings, chunks=len(payloads))
    if all_errors:
        # All or nothing: publishing without a failed source would silently withdraw its published passages.
        codes = sorted({e["code"] for e in all_errors})
        raise KnowledgeBaseUnavailable("KB_SOURCE_ERRORS", f"{len(all_errors)} source error(s): {codes}")
    base = store.active_version()
    previous = store.all_points(base) if base else []
    withdrawn = {str(d["doc_key"]) for d in documents if d.get("withdrawn")}
    final, changes = reconcile(payloads, previous, withdrawn)
    changes["requarantined"] = _requarantine_renamed(final)
    report["changes"] = changes
    vectors = expected_vectors()  # a changed embedding model is a change: every point is re-embedded
    for p in final:
        p["vectors"] = dict(vectors)
    if not any(p.get("status") == "active" for p in final):
        raise KnowledgeBaseUnavailable("KB_EMPTY", "the next version would have no servable passages")
    if not force and base is not None and canonical_state(final) == canonical_state(previous):
        report.update(status="unchanged", version=base)
        return
    _publish(final, base, report, force=force)
    report["deleted_versions"] = lifecycle.gc(KEEP_VERSIONS)


def ingest(*, trigger: str = "cli", force: bool = False) -> dict[str, Any]:
    """Ingest every discovered source into a new published version (Qdrant store only).

    `force` (`kb reindex`) publishes even when nothing changed and re-embeds every point instead of reusing vectors.
    """
    if store.store_kind() != "qdrant":
        raise KnowledgeBaseUnavailable(
            "KB_STORE_UNAVAILABLE", f"ingestion needs the qdrant store; set {store.STORE_ENV}=qdrant"
        )
    report: dict[str, Any] = {
        "run_at": utc_now().isoformat(),
        "trigger": trigger,
        "operator": getpass.getuser(),
        "pipeline": PIPELINE_VERSION,
    }
    try:
        with writer_lock():
            _run(report, force=force)
    except KnowledgeBaseUnavailable as exc:
        report.update(status="failed", error_code=exc.code, message=str(exc)[:500])
        _write_audit(report)
        raise
    _write_audit(report)
    store.clear_caches()
    return report


def _audited(action: str, fn: Any) -> dict[str, Any]:
    if store.store_kind() != "qdrant":
        raise KnowledgeBaseUnavailable("KB_STORE_UNAVAILABLE", f"{action} needs the qdrant store")
    report: dict[str, Any] = {"run_at": utc_now().isoformat(), "trigger": action, "operator": getpass.getuser()}
    try:
        with writer_lock():
            report.update(fn())
    except KnowledgeBaseUnavailable as exc:
        report.update(status="failed", error_code=exc.code, message=str(exc)[:500])
        _write_audit(report)
        raise
    _write_audit(report)
    return report


def rollback_published(to: str | None = None) -> dict[str, Any]:
    """Re-publish an older kept version (the newest older one by default); audited, under the writer lock."""
    return _audited("rollback", lambda: lifecycle.rollback(to))


def gc_versions(keep: int = KEEP_VERSIONS) -> dict[str, Any]:
    """Delete all but the newest `keep` versions (never the published one); audited, under the writer lock."""
    return _audited("gc", lambda: {"status": "ok", "deleted_versions": lifecycle.gc(keep)})


def validate_published() -> dict[str, Any]:
    """Check what is published now: citation-ID rules, and for Qdrant the stored version itself."""
    kind = store.store_kind()
    if kind == "legacy_file":
        records = store.read_jsonl_passages(store.legacy_corpus_path())
        ids = [str(r["passage_id"]) for r in records]
        problems = [f"{cid}: {why}" for cid in ids if (why := citation_id_problem(cid))]
        problems += [f"{cid}: duplicate passage_id" for cid in sorted({c for c in ids if ids.count(c) > 1})]
        return {"store": kind, "chunks": len(records), "problems": problems, "warnings": []}
    version = store.active_version()
    if version is None:
        raise KnowledgeBaseUnavailable("KB_NOT_INITIALISED", "nothing is published; run `kb ingest`")
    backend = store.get_backend()
    stored = store.call_backend("scroll", backend.scroll, version, with_vectors=True)
    payloads = sorted((pl for _, _, pl in stored), key=lambda pl: int(pl.get("ordinal", 0)))  # quarantined included
    dims = {k: len(v) for k, v in stored[0][1].items()} if stored else {LSA_VECTOR: 0}
    problems = validate_version(version, payloads, dims)
    problems += [f"{p['chunk_id']}: {why}" for p in payloads if (why := citation_id_problem(str(p["chunk_id"])))]
    return {
        "store": kind,
        "version": version,
        "chunks": len(payloads),
        "problems": problems,
        "warnings": category_warnings(payloads),
    }
