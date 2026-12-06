# Retrieval (`compliance-kb`): pipeline, evaluation and decisions

The `compliance-kb` MCP server answers `search_regulations` over the regulatory corpus. Agents cite what it returns, and Verifier v2 accepts a citation only if the passage is in the corpus **and** was retrieved in the same run. Since 2026-12-05 one pipeline runs everywhere: the app, the evaluations, keyless replay, CI and the tests.

## 1. Pipeline

| Stage | What it does | Where / setting |
|---|---|---|
| Corpus | 167 passages (147 regulatory, 20 internal SOP), 100–146 words each, built by `python -m data.regulatory_corpus.build_corpus_v2` | `data/regulatory_corpus/indian_aml_corpus.jsonl` |
| Lexical | Our own BM25 over `clause_id + title + category + text` (a test proves it equals `rank-bm25` with Lucene IDF) | `src/mcp_servers/compliance_kb.py` |
| Dense | `sentence-transformers/all-MiniLM-L6-v2` (384-d) passage vectors, searched in Qdrant | `src/mcp_servers/vector_store.py`, `retrieval.dense_encoder` |
| Fusion | Reciprocal Rank Fusion of the BM25 and dense rankings (`rrf_k` 60, ranks from 1) | `retrieval.rrf_k` |
| Rerank | `cross-encoder/ms-marco-MiniLM-L-6-v2` re-scores the RRF shortlist of 30 | `retrieval.reranker`, `retrieval.rerank_shortlist` |
| Abstention | No answer when the top cross-encoder score is below 0.13 | `retrieval.reranker_abstain_min` |
| Filters | Optional `source_type` and `as_of_date` (YYYY-MM-DD; excludes passages effective later) | `SearchRegulationsInput` |
| Decomposition | A query containing `;` is also searched per part (up to 3) and the results are fused | `compliance_kb.py` |

Every knob lives in `config/models.yaml -> retrieval`. `retrieval_settings()` raises `RetrievalConfigError` for any other configuration, so there is no silent fallback: if a model cannot load or Qdrant is unreachable, the search fails.

**Where Qdrant runs** (`QDRANT_URL`):
- `:memory:` (default): embedded local mode, filled from the corpus when `compliance-kb` starts. Used by tests, CI and evaluations.
- a directory: embedded and persisted.
- an http URL: the Compose `qdrant` service (127.0.0.1:6334), filled by the one-shot `qdrant-ingest` job (`scripts/ingest_corpus.py`, `make ingest-corpus`; idempotent, content-addressed collections, points keyed by passage ID).

## 2. How it is measured

- **Benchmark:** `eval/retrieval_bench_v2.jsonl`, 110 queries (88 answerable, 22 unanswerable to test abstention).
- **Frozen split:** `eval/retrieval_bench_v2_split.json`, stratified by query type: tune 66 / test 44. Choices are made on tune and reported on test, with paired bootstrap CIs (10k resamples).
- **Command:** `python -m src.cli retrieval-bench --report` for the four pipelines (`bm25_only`, `dense_only`, `hybrid_rrf`, `hybrid_rrf_rerank`). Experiment arms: `python -m eval.retrieval_eval --pipeline-config config/experiments/retrieval/<arm>.yaml`.
- **Results:** the "Retrieval v2 Benchmark" section of [`evaluation_report.md`](evaluation_report.md), generated from `eval/replay_bundle/retrieval_v2_summary.json`. On the test split the default pipeline reaches Recall@5 0.976, nDCG@5 0.911 and abstention F1 1.000, against Recall@5 0.890 for BM25 alone.
- **RAGAS:** `python -m eval.ragas_llm --mode replay` gives ID-based context precision and recall next to our metrics. Its LLM-judged faithfulness and relevancy have no human calibration and are not quoted as results.

## 3. Decisions and the evidence behind them

| Decision | Evidence |
|---|---|
| **Cross-encoder rerank** replaced a hand-weighted feature reranker | The weighted reranker was significantly worse than plain RRF on test (nDCG@5 −0.007, CI excludes 0). The cross-encoder raised test Recall@5 to 0.976 and its score separates unanswerable queries cleanly. |
| **Abstention from the cross-encoder score** (0.13) | The old abstention thresholds were fit on all 110 queries and sat at a knife edge (+10% caused 3 false abstentions on tune). |
| **Domain synonym table removed** | 31 of its 41 stems matched benchmark query words, 22 of them exactly one query: it was fitted to the benchmark. Removing it did not lower test Recall@5. |
| **MiniLM bi-encoder in Qdrant as the only dense arm** (owner's decision, 2026-12-05) | It matches the earlier LSA arm on the benchmark (test Recall@5 0.976, nDCG@5 0.911), and gives the project a real learned embedding and vector store. Accepted trade-off: the deterministic rule engine turns 4 benign dev cases into `request_info`, because one topic fills the top five and the commercial-verification clause drops out (`docs/preregistration.md`, amendments 2026-12-05b/c). The LSA code was then removed. |
| **No LLM query rewriting** | HyDE (nDCG@5 −0.053) and multi-query (−0.081) were significantly worse than the default on test; step-back was not better. Each would also add an LLM call per search. |
| **No digit tokens** | Keeping 1-digit or section-number tokens did not help the benchmark and changed rule-engine decisions on dev cases. |
| **Own BM25 kept** | Identical to `rank-bm25`; switching would only add a dependency. |

## 4. Known limitations

1. **Unseen phrasing.** One held-out natural-language check (28 queries, run once on 2026-12-04) reached Recall@5 0.161 overall, and 0.423 on the 13 queries whose labels exist in the current corpus. The file predates the corpus v2 passage IDs and needs re-labelling. Benchmark numbers overstate generalisation to new phrasing.
2. **Compound queries.** Agents send `;`-joined queries, which the benchmark does not contain. 24 draft compound queries (`eval/retrieval_bench_compound_draft.jsonl`) wait for human labels before decomposition on/off can be measured; the harness refuses unlabelled rows.
3. **Latency.** A compound agent query runs several cross-encoder searches; its p95 exceeded the 300 ms target (528 ms, measured on 2026-12-05).
4. **Small test split.** 35 answerable test queries can only detect differences of about 5 points.
5. **Corpus not human-verified.** Every passage carries `human_verified: false` until checked against the Gazette, RBI, FIU-IND and FATF originals (`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).
