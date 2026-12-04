"""
Text features and per-process retrieval settings for compliance-kb.

* `retrieval_settings()` is `config/models.yaml -> retrieval`, unless an experiment harness installed an override with
  `set_retrieval_override` (`python -m eval.retrieval_eval --pipeline-config ...`, RAG review Wave 1).
* Tokenisation, sub-word n-grams, domain-concept expansion and the dense feature bag, all driven by those settings.
* `doc_family_filter`: query words that name a document family (RBI, FIU-IND, PMLA, ...) restrict retrieval to it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import re
from typing import Optional

from src.config import get_policy
from src.core.policy import RetrievalPolicy
from src.mcp_servers.retrieval_lexicon import _STOPWORDS, DOMAIN_CONCEPTS

_OVERRIDE: Optional[RetrievalPolicy] = None
_ON_CHANGE: list[Callable[[], None]] = []


def retrieval_settings() -> RetrievalPolicy:
    return _OVERRIDE if _OVERRIDE is not None else get_policy().retrieval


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
    keep_digits = retrieval_settings().keep_short_number_tokens
    return [
        t for t in raw_tokens(text) if (len(t) >= 2 or (keep_digits and t.isdigit())) and t not in _STOPWORDS
    ]


def ngrams(word: str) -> list[str]:
    padded = f"<{word}>"
    return [f"g:{padded[i : i + n]}" for n in (3, 4) for i in range(max(0, len(padded) - n + 1))]


def concept_tokens(word: str) -> list[str]:
    if not retrieval_settings().use_domain_concepts:
        return []
    return [f"c:{syn}" for stem, syns in DOMAIN_CONCEPTS.items() if word.startswith(stem) for syn in syns]


def dense_features(text: str) -> Counter[str]:
    weight = retrieval_settings().dense_feature_weight
    feats: Counter[str] = Counter()
    for w in content_tokens(text):
        feats[f"w:{w}"] += weight
        feats.update(ngrams(w))
        for tok in concept_tokens(w):
            feats[tok] += weight
    return feats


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
