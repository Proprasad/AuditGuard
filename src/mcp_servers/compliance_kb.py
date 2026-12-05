"""
MCP Server: compliance-kb (READ). Tools: `search_regulations`, `get_clause_by_id`. Settings: `config/models.yaml ->
retrieval` (RAG review: docs/audit/RAG_REVIEW.md).

Pipelines: `bm25_only` (Okapi BM25), `dense_only` (LSA: SVD over TF-IDF + sub-word n-grams, or a bi-encoder),
`hybrid_rrf` (Reciprocal Rank Fusion of both) and `hybrid_rrf_rerank` (default: the RRF shortlist re-ranked by a
cross-encoder, abstaining on a low cross-encoder score; without the [rag] extra the weighted feature reranker and the
calibrated BM25/dense/coverage abstention run instead, labelled in `auditguard_retrieval_backend_total`). Dense
candidates come from Qdrant when `retrieval.vector_store: qdrant`, else from in-process NumPy exact search.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from contextvars import ContextVar
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any

from fastmcp import FastMCP
import numpy as np

from src.mcp_servers import neural_retrieval
from src.mcp_servers.annotations import READ_ONLY_TOOL
from src.mcp_servers.retrieval_lexicon import _STOPWORDS, DOMAIN_CONCEPTS
from src.mcp_servers.retrieval_models import (
    DEFAULT_RETRIEVAL_MODE,
    GetClauseInput,
    RegulationClause,
    RetrievalMode,
    SearchRegulationsInput,
    SearchRegulationsOutput,
    SourceFilter,
)
from src.mcp_servers.vector_store import qdrant_candidates
from src.observability.metrics import RETRIEVAL_BACKEND_TOTAL, RETRIEVAL_LATENCY
from src.mcp_servers.retrieval_text import (
    content_tokens,
    dense_features,
    doc_family_filter,
    on_settings_change,
    retrieval_settings,
    set_retrieval_override,
    split_compound,
)

mcp = FastMCP(
    name="compliance-kb",
    instructions="Read-only access to Indian AML/KYC regulatory knowledge base and internal SOPs. "
    "Supports BM25, dense semantic vectors, hybrid RRF, reranking, abstention, and source filtering.",
)


logger = logging.getLogger("auditguard.compliance_kb")


class RetrievalBackendUnavailable(RuntimeError):
    """A configured retrieval model (bi-encoder or cross-encoder) cannot be loaded. There is no fallback: the search
    fails, so a run can never silently rank with a different backend than the one configured (owner, 2026-12-05)."""


# LSA attributes, built on first use only. With a learned dense encoder configured they are never built.
_LSA_ATTRS = frozenset({"feat_to_col", "vec_idf", "svd_proj", "doc_dense_matrix", "tfidf_unit"})
_BACKEND_OVERRIDE: str | None = None
_LAST_RANKER: ContextVar[str] = ContextVar("auditguard_last_ranker", default="none")


def set_backend_override(backend: str | None) -> None:
    """Process-level override of `retrieval.backend` (used by `retrieval-bench --backend`)."""
    global _BACKEND_OVERRIDE
    _BACKEND_OVERRIDE = backend


def _active_backend() -> str:
    return _BACKEND_OVERRIDE or retrieval_settings().backend


def _neural_models() -> tuple[str | None, str | None]:
    """(bi-encoder, cross-encoder) model ids in use; None means the builtin LSA arm / feature reranker."""
    cfg = retrieval_settings()
    if _active_backend() == "neural":
        return cfg.embedding_model, cfg.reranker_model
    encoder = None if cfg.dense_encoder == "builtin" else cfg.dense_encoder
    reranker = None if cfg.reranker in ("weighted", "none") else cfg.reranker
    return encoder, reranker


_content_tokens, _dense_features = content_tokens, dense_features  # see src/mcp_servers/retrieval_text.py
__all__ = [
    "DEFAULT_RETRIEVAL_MODE", "DOMAIN_CONCEPTS", "GetClauseInput", "RegulationClause", "RetrievalMode",
    "SearchRegulationsInput", "SearchRegulationsOutput", "SourceFilter", "_STOPWORDS", "set_retrieval_override",
]


class HybridRegulatoryIndex:
    """BM25 + Dense SVD Semantic Vector + RRF + Cross-Feature Reranker with Calibrated Abstention."""

    def __init__(self, clauses: list[RegulationClause], dense_dim: int | None = None) -> None:
        self.clauses = clauses
        self.n_docs = max(len(clauses), 1)
        self.doc_tokens: list[list[str]] = []
        self.doc_tf: list[Counter[str]] = []
        self.doc_freqs: Counter[str] = Counter()
        self.doc_lens: list[int] = []
        for c in clauses:
            toks = _content_tokens(f"{c.clause_id} {c.title} {c.category.replace('_', ' ')} {c.text}")
            self.doc_tokens.append(toks)
            self.doc_tf.append(Counter(toks))
            self.doc_lens.append(max(len(toks), 1))
            for t in set(toks):
                self.doc_freqs[t] += 1
        self.avgdl = sum(self.doc_lens) / self.n_docs if self.doc_lens else 1.0
        # LSA is the dense arm only when `dense_encoder: builtin` (the keyless CI profile). It is built lazily on first
        # use, so the default profile (MiniLM in Qdrant) never builds it and cannot fall back to it.
        self._dense_dim = dense_dim or retrieval_settings().dense_dim

    def __getattr__(self, name: str) -> Any:
        if name in _LSA_ATTRS:
            self._build_dense_svd_index(self._dense_dim)
            return object.__getattribute__(self, name)
        raise AttributeError(name)

    def _build_dense_svd_index(self, dense_dim: int) -> None:
        raw_vecs = [
            _dense_features(f"{c.clause_id} {c.title} {c.category.replace('_', ' ')} {c.text}")
            for c in self.clauses
        ]
        vec_df: Counter[str] = Counter()
        for fv in raw_vecs:
            for k in fv:
                vec_df[k] += 1
        vocab = sorted(vec_df.keys())
        self.feat_to_col: dict[str, int] = {k: i for i, k in enumerate(vocab)}
        self.vec_idf = np.array(
            [math.log((self.n_docs + 1.0) / (vec_df[k] + 0.5)) + 1.0 for k in vocab],
            dtype=np.float32,
        )
        mat = np.zeros((len(self.clauses), max(len(vocab), 1)), dtype=np.float32)
        for row_idx, fv in enumerate(raw_vecs):
            for k, cnt in fv.items():
                col = self.feat_to_col[k]
                mat[row_idx, col] = float(cnt) * float(self.vec_idf[col])
        row_norms = np.linalg.norm(mat, axis=1, keepdims=True)
        row_norms[row_norms == 0.0] = 1.0
        tfidf_unit = mat / row_norms
        k_dim = min(dense_dim, min(tfidf_unit.shape)) if tfidf_unit.size else 1
        u, s, vt = np.linalg.svd(tfidf_unit, full_matrices=False)
        self.svd_proj = vt[:k_dim, :].T.astype(np.float32)  # (V, k)
        dense_docs = (u[:, :k_dim] * s[:k_dim]).astype(np.float32)
        d_norms = np.linalg.norm(dense_docs, axis=1, keepdims=True)
        d_norms[d_norms == 0.0] = 1.0
        self.doc_dense_matrix = dense_docs / d_norms  # (N, k) L2-normalized float32 embeddings
        self.tfidf_unit = tfidf_unit

    def _allowed_indices(
        self, source_type: SourceFilter, query: str = "", as_of_date: str | None = None
    ) -> list[int]:
        base = [
            i for i, c in enumerate(self.clauses)
            if (source_type == "all" or c.source_type == source_type)
            and (as_of_date is None or not c.effective_date or c.effective_date[:10] <= as_of_date)
        ]
        families = doc_family_filter(query)
        narrowed = [i for i in base if self.clauses[i].clause_id.startswith(families)] if families else []
        return narrowed or base  # a filter that matches nothing falls back to the unfiltered set

    def _encode_query_dense(self, query: str) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
        fv = _dense_features(query)
        q_sparse = np.zeros(len(self.feat_to_col), dtype=np.float32)
        for k, cnt in fv.items():
            col = self.feat_to_col.get(k)
            if col is not None:
                q_sparse[col] = float(cnt) * float(self.vec_idf[col])
        sn = float(np.linalg.norm(q_sparse)) or 1.0
        q_unit = q_sparse / sn
        q_dense = q_unit @ self.svd_proj
        dn = float(np.linalg.norm(q_dense)) or 1.0
        return q_dense / dn, q_unit

    def bm25_scores_all(self, query: str) -> tuple[list[float], int]:
        q_toks = _content_tokens(query)
        ret = retrieval_settings()
        k1, b = float(ret.bm25_k1), float(ret.bm25_b)
        matched_q_terms = sum(1 for qt in set(q_toks) if self.doc_freqs.get(qt, 0) > 0)
        scores = [0.0] * len(self.clauses)
        for idx, tf_map in enumerate(self.doc_tf):
            dl = self.doc_lens[idx]
            total = 0.0
            for qt in q_toks:
                df = self.doc_freqs.get(qt, 0)
                if df == 0:
                    continue
                idf = math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))
                tf = tf_map.get(qt, 0)
                if tf > 0:
                    denom = tf + k1 * (1.0 - b + b * (dl / self.avgdl))
                    total += idf * ((tf * (k1 + 1.0)) / denom)
            scores[idx] = total
        return scores, matched_q_terms

    def dense_scores_all(self, query: str) -> list[float]:
        if not self.clauses:
            return []
        q_dense, q_unit = self._encode_query_dense(query)
        svd_cos = self.doc_dense_matrix @ q_dense
        subword_cos = self.tfidf_unit @ q_unit
        blend = retrieval_settings().dense_blend
        blended = float(blend.svd) * svd_cos + float(blend.subword) * subword_cos
        return [float(x) for x in blended]

    def _top_term_coverage(self, q_toks: list[str], top_idx: int) -> float:
        q_set = set(q_toks)
        if not q_set:
            return 0.0
        return len(q_set & set(self.doc_tokens[top_idx])) / len(q_set)

    def _should_abstain(
        self,
        mode: str,
        top_bm25: float,
        top_dense: float,
        top_cov: float,
        matched_terms: int,
        q_tok_count: int,
    ) -> tuple[bool, str]:
        if q_tok_count == 0:
            return True, "Empty or stopword-only query."
        ab = retrieval_settings().abstention
        bm25_min, bm25_soft_min, per_tok_min = float(ab.bm25_min), float(ab.bm25_soft_min), float(ab.bm25_per_token)
        dense_min, cov_min = float(ab.dense_min), float(ab.coverage_min)
        min_terms = 1 if q_tok_count <= 2 else ab.term_hit_min
        bm25_per_tok = top_bm25 / max(q_tok_count, 1)
        if q_tok_count <= 3:
            if matched_terms < min_terms or (
                top_bm25 < float(ab.short_query_bm25_min) and top_dense < float(ab.short_query_dense_min)
            ):
                return True, f"Short query lacks in-domain AML/KYC match (bm25={top_bm25:.2f}, dense={top_dense:.3f})."
            return False, ""
        if mode == "bm25_only":
            if matched_terms < min_terms or top_bm25 < bm25_min or (bm25_per_tok < per_tok_min and top_cov < cov_min):
                return True, f"BM25 evidence below threshold (bm25={top_bm25:.2f}, per_tok={bm25_per_tok:.2f})."
            return False, ""
        if mode in ("dense_only", "vector_only"):
            if top_dense < dense_min:
                return True, f"Dense similarity below threshold ({top_dense:.3f} < {dense_min})."
            return False, ""
        if matched_terms < min_terms and top_dense < float(ab.low_term_dense_min):
            return True, f"Insufficient domain term overlap (terms={matched_terms}, dense={top_dense:.3f})."
        if (bm25_per_tok < per_tok_min and top_cov < cov_min) or (top_bm25 < bm25_soft_min and top_dense < dense_min):
            return (
                True,
                f"Hybrid evidence below threshold (bm25={top_bm25:.2f}, cov={top_cov:.2f}, dense={top_dense:.3f}).",
            )
        return False, ""

    def _rerank_candidates(
        self,
        query: str,
        candidates: list[int],
        rrf_map: dict[int, float],
        bm25_all: list[float],
        dense_all: list[float],
    ) -> list[tuple[int, float]]:
        q_low = query.lower()
        q_toks = _content_tokens(query)
        q_set = set(q_toks)
        q_bigrams = {f"{q_toks[i]}_{q_toks[i + 1]}" for i in range(len(q_toks) - 1)}
        max_rrf = max(rrf_map.values(), default=1.0) or 1.0
        max_bm25 = max((bm25_all[i] for i in candidates), default=1.0) or 1.0
        max_dense = max((dense_all[i] for i in candidates), default=1.0) or 1.0
        w = retrieval_settings().rerank_weights
        w_rrf, w_bm25, w_dense, w_cov = float(w.rrf), float(w.bm25), float(w.dense), float(w.coverage)
        w_bg, w_title, w_id = float(w.bigram), float(w.title), float(w.id_hit)
        out: list[tuple[int, float]] = []
        for idx in candidates:
            c = self.clauses[idx]
            d_toks = self.doc_tokens[idx]
            d_bigrams = {f"{d_toks[i]}_{d_toks[i + 1]}" for i in range(len(d_toks) - 1)}
            rrf_norm = rrf_map.get(idx, 0.0) / max_rrf
            bm25_norm = bm25_all[idx] / max_bm25
            dense_norm = max(0.0, dense_all[idx]) / max_dense
            cov = len(q_set & set(d_toks)) / max(len(q_set), 1)
            bg = (len(q_bigrams & d_bigrams) / max(len(q_bigrams), 1)) if q_bigrams else 0.0
            id_hit = w_id if c.clause_id.lower() in q_low else 0.0
            title_toks = set(_content_tokens(c.title))
            title_hit = len(q_set & title_toks) / max(len(q_set), 1)
            score = min(
                0.9999,
                round(
                    w_rrf * rrf_norm
                    + w_bm25 * bm25_norm
                    + w_dense * dense_norm
                    + w_cov * cov
                    + w_bg * bg
                    + w_title * title_hit
                    + id_hit,
                    4,
                ),
            )
            out.append((idx, score))
        out.sort(key=lambda x: -x[1])
        return out

    def search_with_status(
        self,
        query: str,
        top_k: int = 5,
        mode: str = DEFAULT_RETRIEVAL_MODE,
        source_type: SourceFilter = "all",
        as_of_date: str | None = None,
    ) -> tuple[list[RegulationClause], bool, str]:
        allowed = self._allowed_indices(source_type, query, as_of_date)
        if not allowed:
            return [], True, f"No passages available for source_type={source_type!r}, as_of_date={as_of_date!r}."
        q_toks = _content_tokens(query)
        bm25_all, matched_terms = self.bm25_scores_all(query)
        neural = self._neural()
        # The configured dense arm only: a learned encoder when one is configured, LSA only in the keyless profile.
        uses_encoder = neural is not None and neural.has_encoder
        dense_all = neural.dense_scores_all(query) if uses_encoder else self.dense_scores_all(query)
        best_bm25_idx = max(allowed, key=lambda i: bm25_all[i])
        top_bm25 = bm25_all[best_bm25_idx]
        top_dense = max((dense_all[i] for i in allowed), default=0.0)
        top_cov = self._top_term_coverage(q_toks, best_bm25_idx)
        if not q_toks:
            return [], True, "Empty or stopword-only query."
        by_reranker = self._abstains_by_reranker(mode, neural)
        if not by_reranker:
            abstain, reason = self._should_abstain(mode, top_bm25, top_dense, top_cov, matched_terms, len(q_toks))
            if abstain:
                return [], True, reason

        if mode == "bm25_only":
            ranked = sorted(allowed, key=lambda i: -bm25_all[i])[:top_k]
            denom = max(top_bm25, 1e-6)
            hits = [(i, round(bm25_all[i] / denom, 4)) for i in ranked if bm25_all[i] > 0]
            return [self.clauses[i].model_copy(update={"relevance_score": s}) for i, s in hits], False, ""

        stored = qdrant_candidates(self, query, max(top_k, retrieval_settings().top_k_dense), source_type)
        if stored is not None:  # dense candidates from the vector store (same IDs as NumPy exact search: RAG R8)
            dense_all = [0.0] * len(self.clauses)
            for pos, score in stored:
                dense_all[pos] = score
        if mode in ("dense_only", "vector_only"):
            ranked = sorted(allowed, key=lambda i: -dense_all[i])[:top_k]
            hits = [(i, round(max(0.0, dense_all[i]), 4)) for i in ranked if dense_all[i] > 0]
            return [self.clauses[i].model_copy(update={"relevance_score": s}) for i, s in hits], False, ""

        final, empty_reason = self._fuse_and_rank(query, allowed, top_k, mode, bm25_all, dense_all, neural)
        if empty_reason:
            return [], True, empty_reason
        floor = float(retrieval_settings().reranker_abstain_min)
        if by_reranker and (not final or final[0][1] < floor):
            top = final[0][1] if final else 0.0
            return [], True, f"Cross-encoder relevance below threshold ({top:.3f} < {floor})."
        return [self.clauses[i].model_copy(update={"relevance_score": s}) for i, s in final], False, ""

    @staticmethod
    def _abstains_by_reranker(mode: str, neural: Any) -> bool:
        """`abstention_signal: reranker` applies only where a cross-encoder scores the final ranking."""
        cfg = retrieval_settings()
        return (
            cfg.abstention_signal == "reranker"
            and mode == "hybrid_rrf_rerank"
            and neural is not None
            and neural.has_reranker
        )

    def _fuse_and_rank(
        self,
        query: str,
        allowed: list[int],
        top_k: int,
        mode: str,
        bm25_all: list[float],
        dense_all: list[float],
        neural: Any,
    ) -> tuple[list[tuple[int, float]], str]:
        """RRF over BM25 + dense candidates, then the configured final ranking; returns (hits, empty_reason)."""
        ret_cfg = retrieval_settings()
        bm25_ranked = sorted(allowed, key=lambda i: -bm25_all[i])[: ret_cfg.top_k_bm25]
        dense_ranked = sorted(allowed, key=lambda i: -dense_all[i])[: ret_cfg.top_k_dense]
        rrf_k = ret_cfg.rrf_k
        rrf_scores: dict[int, float] = {}
        for rank, idx in enumerate(bm25_ranked, start=1):
            if bm25_all[idx] > 0:
                rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (rrf_k + rank)
        for rank, idx in enumerate(dense_ranked, start=1):
            if dense_all[idx] > 0:
                rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (rrf_k + rank)
        if not rrf_scores:
            return [], "No positive lexical or semantic matches."

        pool_limit = max(top_k, ret_cfg.rerank_shortlist)
        top_cands = sorted(rrf_scores, key=lambda i: -rrf_scores[i])[:pool_limit]
        if mode == "hybrid_rrf" or (ret_cfg.reranker == "none" and _active_backend() != "neural"):
            max_r = max(rrf_scores.values(), default=1.0) or 1.0
            final, used = [(i, round(rrf_scores[i] / max_r, 4)) for i in top_cands[:top_k]], "rrf"
        elif neural is not None and neural.has_reranker:
            final, used = neural.rerank(query, top_cands)[:top_k], "cross-encoder"
        else:
            final = self._rerank_candidates(query, top_cands, rrf_scores, bm25_all, dense_all)[:top_k]
            configured = ret_cfg.reranker == "weighted" and _active_backend() != "neural"
            used = "weighted" if configured else "weighted-fallback"
        RETRIEVAL_BACKEND_TOTAL.labels(component="reranker", backend=used).inc()
        _LAST_RANKER.set(used)
        return final, ""

    def _neural(self) -> Any:
        """The cached neural models in use, or None when none is configured (keyless profile). Fails closed."""
        encoder, reranker = _neural_models()
        if encoder is None and reranker is None:
            return None
        cfg = retrieval_settings()
        try:
            return neural_retrieval.get_neural_retriever(
                [f"{c.title}. {c.text}" for c in self.clauses],
                encoder,
                reranker,
                cfg.embedding_query_prefix,
                cfg.embedding_doc_prefix,
            )
        except neural_retrieval.NeuralBackendUnavailable as exc:
            logger.error("configured retrieval models unavailable (encoder=%s, reranker=%s): %s", encoder, reranker, exc)
            raise RetrievalBackendUnavailable(
                f"configured retrieval models unavailable (encoder={encoder}, reranker={reranker}): {exc}"
            ) from exc

    def search(
        self,
        query: str,
        top_k: int = 5,
        mode: str = DEFAULT_RETRIEVAL_MODE,
        source_type: SourceFilter = "all",
    ) -> list[RegulationClause]:
        clauses, _, _ = self.search_with_status(query, top_k=top_k, mode=mode, source_type=source_type)
        return clauses


_index_singleton: HybridRegulatoryIndex | None = None


def reset_regulatory_index() -> None:
    global _index_singleton
    _index_singleton = None


on_settings_change(reset_regulatory_index)  # a retrieval override (experiment arm) rebuilds the index


def get_regulatory_index() -> HybridRegulatoryIndex:
    global _index_singleton
    if _index_singleton is not None:
        return _index_singleton
    corpus_path = Path(__file__).resolve().parents[2] / "data" / "regulatory_corpus" / "indian_aml_corpus.jsonl"
    clauses: list[RegulationClause] = []
    if corpus_path.exists():
        for line in corpus_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            clauses.append(
                RegulationClause(
                    clause_id=str(rec["passage_id"]),
                    source=str(rec.get("doc_title", "AML Corpus")),
                    title=f"{rec.get('doc_title', '')} ({rec.get('clause_number', '')})".strip(),
                    text=str(rec["text"]),
                    relevance_score=0.0,
                    effective_date=str(rec.get("effective_date", "")),
                    category=str(rec.get("category", "")),
                    source_type=str(rec.get("source_type", "regulatory")),
                    source_url=str(rec.get("source_url", "")),
                    retrieval_date=str(rec.get("retrieval_date", "")),
                    human_verified=bool(rec.get("human_verified", False)),
                )
            )
    _index_singleton = HybridRegulatoryIndex(clauses)
    return _index_singleton


def _sync_search_regulations(params: SearchRegulationsInput) -> SearchRegulationsOutput:
    """One search, timed under the backend that ranked it (`none`: no ranking ran, e.g. lexical mode or no matches)."""
    token = _LAST_RANKER.set("none")
    started = time.perf_counter()
    try:
        return _search_regulations(params)
    finally:
        RETRIEVAL_LATENCY.labels(backend=_LAST_RANKER.get()).observe(time.perf_counter() - started)
        _LAST_RANKER.reset(token)


def _search_regulations(params: SearchRegulationsInput) -> SearchRegulationsOutput:
    idx = get_regulatory_index()
    query = params.query
    dec = retrieval_settings().decomposition
    use_decomp = (
        params.mode in ("hybrid_rrf_rerank", "hybrid_rrf")
        and params.decompose
        and any(sep in query for sep in dec.separators)
    )
    if use_decomp:
        rrf_k = retrieval_settings().rrf_k
        w_full, w_sub = float(dec.full_query_weight), float(dec.sub_query_weight)
        parts = split_compound(query)
        if len(parts) >= 2:
            rrf_merged: dict[str, float] = {}
            clause_map: dict[str, RegulationClause] = {}
            # Always include full-query ranking alongside sub-queries to preserve single-topic recall@1.
            full_hits, full_abstain, full_reason = idx.search_with_status(
                query, top_k=max(params.top_k, dec.full_query_top_k), mode=params.mode,
                source_type=params.source_type, as_of_date=params.as_of_date,
            )
            if full_abstain and all(
                idx.search_with_status(
                    sq, top_k=3, mode=params.mode, source_type=params.source_type, as_of_date=params.as_of_date
                )[1]
                for sq in parts
            ):
                return SearchRegulationsOutput(
                    status="ok",
                    clauses=[],
                    query_used=query,
                    retrieval_method=f"decomposed+{params.mode}",
                    abstained=True,
                    abstain_reason=full_reason,
                )
            for rank, c in enumerate(full_hits, start=1):
                rrf_merged[c.clause_id] = rrf_merged.get(c.clause_id, 0.0) + (w_full / (rrf_k + rank))
                clause_map[c.clause_id] = c
            for sq in parts:
                sub_hits, sub_abstain, _ = idx.search_with_status(
                    sq, top_k=max(params.top_k, dec.sub_query_top_k), mode=params.mode,
                    source_type=params.source_type, as_of_date=params.as_of_date,
                )
                if sub_abstain:
                    continue
                for rank, c in enumerate(sub_hits, start=1):
                    rrf_merged[c.clause_id] = rrf_merged.get(c.clause_id, 0.0) + (w_sub / (rrf_k + rank))
                    clause_map[c.clause_id] = c
            top_ids = sorted(rrf_merged, key=lambda cid: -rrf_merged[cid])[: params.top_k]
            max_m = max(rrf_merged.values(), default=1.0) or 1.0
            clauses = [
                clause_map[cid].model_copy(update={"relevance_score": round(rrf_merged[cid] / max_m, 4)})
                for cid in top_ids
            ]
            return SearchRegulationsOutput(
                status="ok",
                clauses=clauses,
                query_used=query,
                retrieval_method=f"decomposed+{params.mode}",
                abstained=len(clauses) == 0,
                abstain_reason="" if clauses else full_reason,
            )

    clauses, abstained, reason = idx.search_with_status(
        query, top_k=params.top_k, mode=params.mode, source_type=params.source_type, as_of_date=params.as_of_date
    )
    return SearchRegulationsOutput(
        status="ok",
        clauses=clauses,
        query_used=query,
        retrieval_method=params.mode,
        abstained=abstained,
        abstain_reason=reason,
    )


@mcp.tool(annotations=READ_ONLY_TOOL)
async def search_regulations(params: SearchRegulationsInput) -> SearchRegulationsOutput:
    """Search the Indian AML/KYC regulatory corpus and internal SOPs with calibrated abstention."""
    return await asyncio.to_thread(_sync_search_regulations, params)


def _sync_get_clause(clause_id: str) -> dict[str, Any]:
    idx = get_regulatory_index()
    for clause in idx.clauses:
        if clause.clause_id == clause_id:
            return {"status": "ok", **clause.model_copy(update={"relevance_score": 1.0}).model_dump()}
    return {
        "status": "error",
        "error_code": "CLAUSE_NOT_FOUND",
        "message": f"No clause found with ID: {clause_id}",
        "clause_id": clause_id,
        "source": "unknown",
        "relevance_score": 0.0,
    }


@mcp.tool(annotations=READ_ONLY_TOOL)
async def get_clause_by_id(params: GetClauseInput) -> dict[str, Any]:
    """Retrieve a specific regulatory passage or internal SOP by its exact passage identifier."""
    return await asyncio.to_thread(_sync_get_clause, params.clause_id)


if __name__ == "__main__":
    from src.mcp_servers.http_auth import serve_mcp

    port = int(os.getenv("MCP_COMPLIANCE_KB_PORT", "8010"))
    serve_mcp(mcp, port=port)
