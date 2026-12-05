"""
Text features and per-process retrieval settings for compliance-kb.

* `retrieval_settings()` is `config/models.yaml -> retrieval`, the one pipeline the app, evaluations, replay and tests
  all run: the MiniLM bi-encoder with its vectors in Qdrant, BM25, RRF and the MiniLM cross-encoder (owner,
  2026-12-05). It refuses a configuration that names NumPy search, the weighted reranker or no cross-encoder
  (`RetrievalConfigError`); there is no keyless profile and no fallback. Only an experiment harness override
  (`set_retrieval_override`, `python -m eval.retrieval_eval --pipeline-config ...`) may select other arms, to measure
  them.
* Tokenisation for BM25, driven by those settings.
* `doc_family_filter`: query words that name a document family (RBI, FIU-IND, PMLA, ...) restrict retrieval to it.
"""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Optional

from src.config import get_policy
from src.core.policy import RetrievalPolicy
from src.mcp_servers.retrieval_lexicon import _STOPWORDS

_OVERRIDE: Optional[RetrievalPolicy] = None
_ON_CHANGE: list[Callable[[], None]] = []


class RetrievalConfigError(RuntimeError):
    """The configured retrieval pipeline is not MiniLM encoding + Qdrant search + cross-encoder reranking."""


def shipped_pipeline_problems(cfg: RetrievalPolicy) -> list[str]:
    """Why `cfg` is not the required pipeline (empty when it is)."""
    problems = []
    if cfg.backend != "builtin":
        problems.append(f"backend={cfg.backend!r} (use dense_encoder and reranker instead)")
    if cfg.reranker in ("weighted", "none"):
        problems.append(f"reranker={cfg.reranker!r} instead of a cross-encoder")
    if cfg.abstention_signal != "reranker":
        problems.append(f"abstention_signal={cfg.abstention_signal!r} instead of the cross-encoder score")
    if cfg.vector_store != "qdrant":
        problems.append(f"vector_store={cfg.vector_store!r} instead of qdrant")
    return problems


def retrieval_settings() -> RetrievalPolicy:
    if _OVERRIDE is not None:
        return _OVERRIDE
    base = get_policy().retrieval
    problems = shipped_pipeline_problems(base)
    if problems:
        raise RetrievalConfigError("retrieval must be MiniLM + Qdrant + cross-encoder: " + "; ".join(problems))
    return base


def pipeline_label() -> str:
    """What ranks the searches of this process, for run manifests and reports."""
    cfg = retrieval_settings()
    return f"{cfg.dense_encoder} in {cfg.vector_store} + {cfg.reranker}"


def on_settings_change(callback: Callable[[], None]) -> None:
    """Register a cache reset (the index singleton) to run whenever the override changes."""
    if callback not in _ON_CHANGE:
        _ON_CHANGE.append(callback)


def set_retrieval_override(policy: Optional[RetrievalPolicy]) -> None:
    """Install (or clear with None) a process-level retrieval policy; dependent caches are reset."""
    global _OVERRIDE
    _OVERRIDE = policy
    for cb in _ON_CHANGE:
        cb()


def raw_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("v-cip", "vcip"))


def content_tokens(text: str) -> list[str]:
    cfg = retrieval_settings()
    keep_digits, section_words = cfg.keep_short_number_tokens, set(cfg.section_number_words)
    raw = raw_tokens(text)
    out: list[str] = []
    for i, t in enumerate(raw):
        short_digit = len(t) < 2 and t.isdigit()
        if short_digit and (keep_digits or (i > 0 and raw[i - 1] in section_words)):
            out.append(t)
        elif len(t) >= 2 and t not in _STOPWORDS:
            out.append(t)
    return out


def doc_family_filter(query: str) -> tuple[str, ...]:
    """passage_id prefixes the query names (empty when `query_filter` is off or nothing matches)."""
    cfg = retrieval_settings()
    if cfg.query_filter != "doc_family_rules":
        return ()
    words = set(raw_tokens(query)) | set(raw_tokens(query.replace("-", "")))  # "FIU-IND" -> fiu, ind, fiuind
    return tuple(prefix for prefix, triggers in cfg.doc_family_triggers.items() if words & set(triggers))


def split_compound(query: str) -> list[str]:
    """Sub-queries of a compound query: split on the configured separators, short fragments dropped."""
    dec = retrieval_settings().decomposition
    parts = [query]
    for sep in dec.separators:
        parts = [p for part in parts for p in part.split(sep)]
    return [p.strip() for p in parts if len(p.strip()) >= dec.min_part_chars][: dec.max_parts]
