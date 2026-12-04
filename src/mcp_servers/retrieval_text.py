"""
Text features and per-process retrieval settings for compliance-kb.

* `retrieval_settings()` is `config/models.yaml -> retrieval`; with `RETRIEVAL_PROFILE=keyless` (evaluations, replay,
  tests) its `keyless_profile` overlay applies. An experiment harness override (`set_retrieval_override`,
  `python -m eval.retrieval_eval --pipeline-config ...`) takes precedence over both.
* Tokenisation, sub-word n-grams, domain-concept expansion and the dense feature bag, all driven by those settings.
* `doc_family_filter`: query words that name a document family (RBI, FIU-IND, PMLA, ...) restrict retrieval to it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import os
import re
from typing import Any, Optional

from src.config import get_policy
from src.core.policy import RetrievalPolicy
from src.mcp_servers.retrieval_lexicon import _STOPWORDS, DOMAIN_CONCEPTS

PROFILE_ENV = "RETRIEVAL_PROFILE"
_OVERRIDE: Optional[RetrievalPolicy] = None
_ON_CHANGE: list[Callable[[], None]] = []
_KEYLESS: dict[int, RetrievalPolicy] = {}


def active_profile() -> str:
    """`keyless` when RETRIEVAL_PROFILE=keyless (evaluations, replay, tests), else `default`."""
    return "keyless" if os.getenv(PROFILE_ENV, "").strip().lower() == "keyless" else "default"


def _keyless(base: RetrievalPolicy) -> RetrievalPolicy:
    cached = _KEYLESS.get(id(base))
    if cached is None:
        merged: dict[str, Any] = {**base.model_dump(mode="json"), **base.keyless_profile}
        cached = _KEYLESS[id(base)] = RetrievalPolicy.model_validate(merged)
    return cached


def retrieval_settings() -> RetrievalPolicy:
    if _OVERRIDE is not None:
        return _OVERRIDE
    base = get_policy().retrieval
    return _keyless(base) if active_profile() == "keyless" else base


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
