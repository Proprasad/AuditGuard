"""
Hand-written retrieval lexicon for compliance-kb: the BM25 stopwords. (The AML synonym table fed only the LSA dense
arm and was removed with it on 2026-12-05.)

Frozen (audit AG-08): `retrieval.stopwords_sha256` in `config/models.yaml` pins this content, and a test fails if it
changes without re-measuring retrieval. Tuning these words against the benchmark would overstate Recall@5.
"""

from __future__ import annotations

# fmt: off
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can", "do", "does", "for",
    "from", "has", "have", "how", "if", "in", "into", "is", "it", "its", "may", "must", "not", "of",
    "on", "or", "shall", "should", "such", "that", "the", "their", "them", "there", "these", "they",
    "this", "to", "under", "was", "were", "what", "when", "where", "which", "who", "will", "with",
    "india", "indian", "act", "section", "rule", "rules", "para", "paragraph", "clause", "law",
    "legal", "bank", "banks", "entity", "entities", "financial", "institution", "institutions",
})
# fmt: on
