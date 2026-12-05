# AuditGuard RAG Review: Stage 1 (read-only)

Date: 2026-12-04. Scope: the `compliance-kb` retrieval pipeline, reviewed against the Week 6 (Intro to RAG, Advanced RAG) and Week 7 (RAG evaluation) material.

Stage 1 changes only two things: this file and the frozen split `eval/retrieval_bench_v2_split.json`. Scratch results are in `runs/rag_review/`: the script `stage1_baseline.py`, plus `stage1_results.json` and `stage1_per_query.json`. Reproduce them with `.venv/bin/python runs/rag_review/stage1_baseline.py`, which takes about 9 s. No held-out material was read. That covers `eval/retrieval_held_out_nl.jsonl` and every golden held-out and challenge split.

## Summary

- **Hybrid BM25 + vectors + RRF works.**
  - Plain RRF beats BM25 alone on the tune split, with a CI that excludes 0.
  - It beats the dense arm alone on the test split, also with a CI that excludes 0.
- **The "reranker" is a hand-weighted feature sum, not a cross-encoder, and it does not help.**
  - On test it lowers nDCG@5 against plain RRF: −0.0067, 95% CI [−0.0138, −0.0009].
  - Recall@5 is unchanged.
  - Uniform weights do as well as the tuned ones.
- **The domain synonym table looks fitted to the benchmark.**
  - 31 of its 41 stems match words in benchmark queries; 22 of those match exactly one query.
  - Removing the table does not hurt test Recall@5 (0.938 without, 0.919 with; CI includes 0).
- **The abstention thresholds sit at a knife edge.**
  - Raising them by 10% creates 3 false abstentions on tune, and Recall@5 drops from 0.912 to 0.855.
  - They were fit on all 110 queries.
- **No vector store starts with `docker compose up`.** The capstone guide requires one, so this is a ✗ against the guide.
- **The "dense" arm is latent semantic analysis**: an SVD over TF-IDF and sub-word n-grams. A real bi-encoder exists only behind `retrieval.backend: neural`, and no run has ever used it with real models: the tests stub it and the `[rag]` extra is not installed.
- **The split cannot reveal overfitting on its own.** The weights, thresholds and lexicon were fit on all 110 queries, so tune and test are both in-sample for those choices. The published 0.915 reproduces exactly on all 110 (0.9148), and test is 0.919. Only the frozen held-out NL file, run once at the end, measures generalisation.

## 1. Frozen tune/test split

The split is in `eval/retrieval_bench_v2_split.json`, together with the SHA-256 of the benchmark file. It is stratified by `query_type`: within each type, queries are ordered by `(int(sha256(query_id)) mod 10, int(sha256(query_id)))`, and the first `round(0.6·n)` go to tune.

Plain `mod 10 < 6` put 68% of the unanswerable queries in tune, which would leave only 7 for test. That would make test abstention meaningless, so the split is stratified instead.

| Type | Tune | Test |
|---|---:|---:|
| paraphrase | 38 | 25 |
| multi_clause | 15 | 10 |
| unanswerable | 13 | 9 |
| **total** | **66** | **44** |

## 2. Current pipeline trace

1. **Ingestion.**
   - `data/regulatory_corpus/build_corpus_v2.py` writes `indian_aml_corpus.jsonl`: 167 passages, 100–146 words each (median 122), 147 regulatory and 20 internal SOP.
   - `get_regulatory_index()` loads it once per process into a singleton (`src/mcp_servers/compliance_kb.py:436-472`).
2. **Index build** (`HybridRegulatoryIndex.__init__`, `compliance_kb.py:141-188`).
   - **BM25 statistics:** computed over `clause_id + title + category + text`.
   - **Dense vectors:**
     - `_dense_features` (`:128-135`) builds a word / char 3–4-gram / domain-concept bag.
     - The bag is weighted by TF-IDF and reduced by SVD to 96 dimensions (`:182-187`). The 96 is hard-coded at `:141`.
     - It is then L2-normalised.
   - **Dense score:** a blend of 0.4 × SVD cosine and 0.6 × sub-word cosine (`:229-237`, `config/models.yaml` `dense_blend`).
   - **Search:** exact NumPy dot products, nothing more.
3. **`search_regulations`** (`compliance_kb.py:475-537`).
   - **Decomposition:** only when the query contains `;` (`:478`). It searches the full query and up to 3 sub-queries, then merges them with weighted RRF; the weights 1.4 and 0.8 are hard-coded at `:501` and `:510`.
   - **`search_with_status`** (`:332-370`):
     - The abstention check runs first (`:245-282`).
     - BM25 (`:208-227`) and dense candidates go through RRF over the top 20 + top 20, with `rrf_k: 60` and ranks starting at 1 (`:384-393`).
     - The candidate pool is `max(top_k, top_k_final·3)`, i.e. 15 (`:397`).
     - The pool is ranked by the weighted feature reranker (`:284-330`), or by a cross-encoder only when `backend: neural` (`:402-405`).
4. **Callers.**
   - **C1/C2:** `gather_regulatory` sends `" ; ".join(case_queries[:3])` with `top_k = retrieval.top_k_final` (5) (`src/agent/gathering.py:299-308`). The queries come from 3 templates: typology, benign hypothesis, missing evidence (`gathering.py:124-137`).
   - **C0:** sends 2 templates with `top_k = 3` (`src/agent/c0_fixed.py:171-176`).
   - **LLM tool calls:** C1 and the C2 regulatory analyst can also call `search_regulations` with their own query and `top_k` (`src/agent/tool_schemas.py:234-238`; prompt rule at `config/prompts/c1_investigator.yaml:30`).
   - **Workbench:** the UI search route `src/api/routes/data.py:63`.
   - **Consequence:** agent queries always contain `;`, so decomposition always fires for agents. Analyst queries joined by "and" or "vs" are never decomposed, although the input docstring says "`;` / `and`" (`compliance_kb.py:78`).
5. **To the LLM.**
   - Retrieved clauses are registered as evidence (`src/agent/tools.py:123-131`).
   - They reach the model inside `<untrusted_data source="tool:search_regulations">` with `clause_id` visible (`src/guardrails/hooks.py:121`, `:280`).
   - Corpus tools are wrapped but not injection-screened (`hooks.py:113`, `:201`).
6. **Citation check.**
   - Verifier v2 requires every cited clause to be in the corpus index **and** in this run's evidence registry (`src/core/verifier.py:198-213`). Uncited or remembered IDs fail closed.
7. **Dead or unwired paths.**
   - **`backend: neural` is never exercised with real models.** The tests stub it (`tests/test_audit_wave2.py:826-845`), and sentence-transformers, rank-bm25 and qdrant-client are not installed in the dev environment.
   - **`qdrant-client`** is listed in `[rag]` (`pyproject.toml:37`) but no code imports it.
   - **`vector_only`** is an undocumented alias of `dense_only` (`compliance_kb.py:44`).

## 3. Baseline numbers (current code, frozen split)

The settings are `top_k=5`, `decompose=True`, builtin backend. Recall@k is capped recall over answerable queries, as in `eval/retrieval_eval.py`. P@5 equals context precision@5 and ctxR equals context recall@5. Latency is per query after warm-up, in-process, on an Apple-silicon CPU.

### Test (44 queries: 35 answerable, 9 unanswerable)

| Pipeline | R@1 | R@3 | R@5 | P@5 | MAP@5 | MRR | nDCG@5 | ctxR | Abst P | Abst R | Abst F1 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bm25_only | 0.886 | 0.795 | 0.891 | 0.354 | 0.806 | 0.924 | 0.860 | 0.891 | 0.900 | 1.000 | 0.947 | 1.26 | 1.60 |
| dense_only | 0.686 | 0.695 | 0.738 | 0.303 | 0.675 | 0.738 | 0.710 | 0.738 | 0.600 | 1.000 | 0.750 | 1.17 | 1.49 |
| hybrid_rrf | 0.914 | 0.876 | 0.919 | 0.360 | 0.841 | 0.948 | **0.890** | 0.919 | 1.000 | 1.000 | 1.000 | 0.91 | 1.41 |
| hybrid_rrf_rerank (default) | 0.914 | 0.829 | 0.919 | 0.360 | 0.828 | 0.945 | 0.883 | 0.919 | 1.000 | 1.000 | 1.000 | 1.15 | 1.98 |

### Tune (66 queries: 53 answerable, 13 unanswerable)

| Pipeline | R@1 | R@3 | R@5 | P@5 | MAP@5 | MRR | nDCG@5 | ctxR | Abst P | Abst R | Abst F1 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bm25_only | 0.830 | 0.780 | 0.855 | 0.328 | 0.770 | 0.865 | 0.819 | 0.855 | 0.786 | 0.846 | 0.815 | 1.23 | 1.62 |
| dense_only | 0.811 | 0.774 | 0.840 | 0.328 | 0.778 | 0.840 | 0.812 | 0.840 | 0.611 | 0.846 | 0.710 | 1.15 | 1.61 |
| hybrid_rrf | 0.887 | 0.884 | 0.918 | 0.347 | 0.849 | 0.925 | 0.889 | 0.918 | 1.000 | 0.846 | 0.917 | 0.90 | 1.68 |
| hybrid_rrf_rerank (default) | 0.906 | 0.874 | 0.912 | 0.343 | 0.855 | 0.934 | 0.893 | 0.912 | 1.000 | 0.846 | 0.917 | 1.18 | 1.77 |

### Per type, test (R@5 / nDCG@5)

| Pipeline | paraphrase (25) | multi_clause (10) |
|---|---|---|
| bm25_only | 0.887 / 0.852 | 0.900 / 0.879 |
| dense_only | 0.713 / 0.688 | 0.800 / 0.765 |
| hybrid_rrf | 0.927 / 0.896 | 0.900 / 0.873 |
| hybrid_rrf_rerank | 0.927 / 0.888 | 0.900 / 0.870 |

**Against the published 0.915:** on all 110 queries the default pipeline reproduces it exactly (R@5 0.9148), with no drop on test (0.919). That is not evidence of generalisation: the reranker weights, abstention thresholds and synonym table were all fit on these same 110 queries, so both splits are in-sample.

### Paired bootstrap, 10k resamples, answerable queries (mean Δ, 95% CI)

| Comparison | Split | ΔR@5 | ΔnDCG@5 | ΔMRR |
|---|---|---|---|---|
| rerank − hybrid_rrf | tune | −0.006 [−0.019, 0] | +0.004 [−0.010, 0.022] | +0.009 [0, 0.028] |
| rerank − hybrid_rrf | test | 0 [0, 0] | **−0.007 [−0.014, −0.001]** | −0.002 [−0.007, 0] |
| hybrid_rrf − bm25 | tune | **+0.063 [0.006, 0.132]** | **+0.070 [0.016, 0.137]** | **+0.060 [0.003, 0.132]** |
| hybrid_rrf − bm25 | test | +0.029 [0, 0.086] | +0.030 [−0.007, 0.094] | +0.024 [−0.014, 0.086] |
| hybrid_rrf − dense | test | **+0.181 [0.071, 0.305]** | **+0.180 [0.078, 0.294]** | **+0.210 [0.095, 0.343]** |

With 35 answerable test queries, the test split can only detect differences of roughly 5 points or more. Smaller arms will mostly tie.

## 4. Overfitting checks

| Check | Tune | Test | Reading |
|---|---|---|---|
| Synonym table removed (`DOMAIN_CONCEPTS = {}`), default pipeline | R@5 0.912 (=), nDCG 0.889 | R@5 **0.938** (+0.019), nDCG 0.894 | The table adds nothing on test (current − ablated: R@5 −0.019 [−0.048, 0]). |
| Synonym table removed, dense_only | R@5 0.827 (−0.013) | R@5 0.767 (+0.029) | Helps only on tune, and not significantly. |
| Uniform reranker weights (1/6 each) | R@5 0.912, nDCG 0.894 | R@5 0.929, nDCG 0.878 | The tuned weights are no better than uniform ones. |
| Abstention thresholds × 0.9 | Abst F1 0.870 (−0.047) | 0.941 (−0.059) | Recall of abstention drops. |
| Abstention thresholds × 1.1 | **3 false abstentions**, R@5 0.855 (−0.057) | 2 false abstentions, R@5 0.876 (−0.043) | The optimum is sharp: thresholds sit at the edge of the benchmark's queries. |

The synonym table overlaps the benchmark: 31 of its 41 stems (`src/mcp_servers/retrieval_lexicon.py:20-62`) occur in benchmark queries, and 22 of those occur in exactly one query (for example "dirty", "smurf"/"dodge", "wedding", "bucket", "math"). The `expansion_table_sha256` guard (`config/models.yaml:264`, `tests/test_audit_wave2.py:854`) freezes the table, but it cannot undo how the table was written.

## 5. Strategy table (course §2) — verdict and the experiment that decides it

| Stage | AuditGuard today | Verdict | Deciding experiment |
|---|---|---|---|
| Document loading | Structured JSONL. Every row has all 10 fields; IDs unique; every `effective_date` parses. 147/167 regulatory passages are `human_verified: false`. | KEEP (flag verification) | none |
| Chunking | Hand-written, one passage per clause group, 100–146 words, no overlap (structure-based). No passage ends mid-sentence. 89 `clause_number`s span sub-clauses; a few combine sections (`PMLA-2002-S3-P03`: "Section 3 & Section 2(1)(u)"). | KEEP. NOT APPLICABLE to test fixed/semantic chunking at 167 passages: re-chunking would invalidate every hand label. | none |
| Embedding | LSA (TF-IDF + sub-word + concept bag → SVD-96), not a learned model. bge-small + query prefix only behind `backend: neural`, never run. | CHANGE (candidate) | R2 |
| Lexical | Okapi BM25, Lucene IDF `log(1 + (N−df+0.5)/(df+0.5))` (never negative, `compliance_kb.py:221`), `k1=1.5, b=0.75`. Tokeniser drops 1-character tokens, and "section"/"rule"/"clause"/"act" are stopwords: "Rule 3(1)(b)" → `[pmlr]`, "Rule 9" → `[pmlr]` (`:111-116`, `retrieval_lexicon.py:16`). | KEEP formula, CHANGE tokeniser (candidate) | R1 (+ rank-bm25 parity) |
| Hybrid fusion | RRF, `rrf_k 60`, depth 20+20, ranks start at 1 (`:388-393`). | KEEP (tune `rrf_k`/depth) | R3 |
| Indexing | Exact NumPy search, rebuilt per process: the correct algorithm at 167 vectors. **No vector store in Compose.** | ADD Qdrant (guide requirement) + parity. NOT APPLICABLE: IVF / hierarchical indices (wrong scale). | R8 |
| Query processing | `;`-only decomposition (always on for agents), synonym table in the dense features; templates in `gathering.py:124-137`. | CHANGE (candidate) | R5 |
| First-stage retrieval | Builtin: the same feature map and projection for queries and documents. Neural: documents without prefix, queries with the bge prefix (`neural_retrieval.py:38-44`), correct for bge. | KEEP | covered by R2 |
| Reranking | Weighted feature sum (7 weights, fit on all 110); no measured gain over plain RRF. A cross-encoder exists only behind `backend: neural`. | CHANGE | R4 |
| Abstention | Hand thresholds on BM25, dense and coverage, fit on all 110; sharp optimum. | CHANGE (refit on tune) | R6 |
| Generation and grounding | `<untrusted_data>` envelope, `clause_id` visible, verifier requires a corpus + this-run citation. Agent temperature 0.1 (`config/models.yaml:43`), not 0. | KEEP. Top-k for agents is untested (C0 uses 3, C1/C2 use 5). | R7 |
| Evaluation | R@1/3/5, MRR, nDCG@5, abstention P/R/F1 (`eval/retrieval_eval.py`). No P@k, MAP, context P/R, CIs, latency or per-type breakdown. Labels are hand-written by the corpus authors (`eval/build_retrieval_bench_v2.py`), so they are not independent of the corpus. 5 queries share a 6-word run with a passage (Q-P034, Q-P036, Q-P041, Q-M007, Q-M008). | ADD metrics (Wave 1) | — |

## 6. Capstone guide compliance

| Requirement | Status |
|---|---|
| Hybrid BM25 + vectors + RRF | ✓ (the vectors are LSA, not a learned embedding model) |
| Reranker | ◐ a hand-weighted feature reranker, **not a cross-encoder**, with no measured gain |
| Query-side technique | ✓ rule-based decomposition (`;` only) + domain synonym expansion |
| Source + date metadata | ✓ `source_type`, `effective_date`, `retrieval_date`, `source_url` on every passage; only `source_type` is filterable |
| Passage-ID citations, verified | ✓ `verifier.py:198-213` |
| Recall@5 on 30+ labelled queries, before/after one change | ◐ 110 labelled queries, but no change has been measured before/after on a split that was not tuned on; the split now exists |
| Vector store started by `docker compose up` | ✗ (a `auditguard-qdrant-1` container from a different Compose project is on 127.0.0.1:6333; this repo's Compose has none) |

## 7. Proposed experiment matrix (Stage 2, Wave 1: tune for choices, test for reporting)

| ID | Variable | Arms | Needs | Estimated runtime |
|---|---|---|---|---|
| R0 | Baseline | 4 pipelines | — | done (9 s) |
| R1 | BM25 `k1`×`b` + tokeniser (keep 1-char section tokens) | 12 + 1 | rank-bm25 (pure Python) for parity | < 1 min |
| R2 | Dense encoder | builtin LSA · bge-small-en-v1.5 · bge-base-en-v1.5 · multilingual-e5-large | `[rag]` extra (torch CPU ≈ 0.8 GB); downloads: bge-small cached, bge-base ≈ 0.44 GB, e5-large ≈ 2.2 GB | 2–5 min (e5-large encode ≈ 1 min) |
| R3 | Fusion | `rrf_k` {10,30,60,100} × depth {10,20,40} on the R2 winner | — | < 1 min |
| R4 | Reranker | none · weighted · MiniLM-L-6 (cached) · MiniLM-L-12 (≈ 0.13 GB) · bge-reranker-v2-m3 (≈ 2.3 GB); shortlist {10,15,30} | `[rag]` | 5–15 min; bge-reranker-v2-m3 likely breaks the 300 ms p95 rule on CPU at shortlist 30 |
| R5 | Query side | none · `;` decomposition · decomposition+ ("and"/"vs") · metadata-filter rules · LLM multi-query (3) · HyDE · step-back | LLM arms: local Qwen, 1 call per query per arm, recorded once into a retrieval cassette, then replayed | rule arms < 1 min; LLM arms ≈ 15–25 min each, and only after the smoke re-recording finishes (the local model server takes one request at a time) |
| R6 | Abstention | thresholds refit on tune · cross-encoder score threshold | R4 winner | < 1 min |
| R7 | Agent `top_k` {3,5,8} | smoke cassette: citation validity, tokens, cost | **re-record of the C1/C2 smoke cassettes per arm** (prompt context changes) | ≈ 1.5–2 h of local LLM time per arm |
| R8 | Vector store parity | Qdrant HNSW (high `ef`) vs NumPy exact: top-k ID identity on all 110, latency | Qdrant container + qdrant-client | ≈ 5 min after the container is up |

Hinglish appears only in the red-team injection memos (`eval/build_red_team_v2.py:90-92`), never in retrieval queries. So the multilingual encoder (e5-large) and reranker (bge-reranker-v2-m3) arms have little case and the largest cost.

Decision rule for a new default, all on test: R@5 not lower; nDCG@5 or MRR higher with a paired 95% CI excluding 0; abstention F1 not lower; p95 ≤ 300 ms after warm-up; models load once per process; CI keyless on the builtin fallback. Ties go to the simpler pipeline.

## 8. Findings

| ID | Severity | Location | Defect | Fix | Requirement |
|---|---|---|---|---|---|
| RAG-01 | HIGH | `src/mcp_servers/retrieval_lexicon.py:20-62` | Synonym table overlaps the benchmark (31/41 stems; 22 match one query only). Removing it does not lower test R@5 (0.938 vs 0.919). | Wave 1: keep it frozen and report results with and without it. Wave 2: drop it from the default unless an arm justifies it on test. | Honest Recall@5 |
| RAG-02 | HIGH | `compliance_kb.py:284-330`, `config/models.yaml:275` | The default reranker is a hand-weighted feature sum fit on all 110 queries. On test it lowers nDCG@5 against plain RRF (CI excludes 0); uniform weights do as well. | R4: a cross-encoder on a shortlist; the weighted reranker becomes the refit offline fallback, or plain RRF if nothing beats it. | Reranker |
| RAG-03 | HIGH | `docker-compose.yml`, `pyproject.toml:37` | No vector store in Compose; `qdrant-client` unused. | Wave 2: a Qdrant service + idempotent ingestion + R8 parity test. | Vector store in `docker compose up` |
| RAG-04 | MEDIUM | `compliance_kb.py:138-188`, `neural_retrieval.py`, `tests/test_audit_wave2.py:826-845` | The dense arm is LSA; the bi-encoder/cross-encoder path has never run with real models (stubbed in tests, `[rag]` not installed). | R2/R4 with the real models; label the backend in the output (`retrieval_backend_used`). | Embedding stage |
| RAG-05 | MEDIUM | `config/models.yaml:284` (`abstention`), `compliance_kb.py:245-282` | Thresholds fit on all 110 queries sit at a knife edge (×1.1 → 3 false abstentions on tune). Test has 9 unanswerable queries, so its F1 = 1.0 says little. | R6: refit on tune only; consider the cross-encoder score as the signal. | Abstention |
| RAG-06 | MEDIUM | `compliance_kb.py:111-116`, `retrieval_lexicon.py:16` | 1-character tokens are dropped and "rule"/"section"/"clause"/"act" are stopwords: "Rule 3(1)(b)" and "Rule 9" both reduce to `[pmlr]`. | R1 arm: keep digit tokens of length 1 (and section patterns such as `3(1)(b)`); measure on tune. | Lexical stage |
| RAG-07 | MEDIUM | `compliance_kb.py:131,134,141,397,481,487,501,505,510` | Magic numbers outside `config/models.yaml`: decomposition RRF weights 1.4/0.8, `len ≥ 8`, max 3 parts, sub-query top_k 8/6, pool ×3, SVD dim 96, feature weight 2. | Wave 1: move them into `retrieval` with their current values (no behaviour change). | Config as truth |
| RAG-08 | LOW | `compliance_kb.py:78,478`, `gathering.py:307`, `c0_fixed.py:175` | Decomposition fires only on `;`: always for agents, never for analyst NL compounds ("and"/"vs"); the docstring claims "and". | R5 "decomposition+" arm; correct the docstring. | Query side |
| RAG-09 | LOW | `eval/retrieval_eval.py` | No P@k, MAP@5, context P/R, CIs, latency, per-type or split reporting. | Wave 1 (`--pipeline-config`, metrics, CIs). | Evaluation |
| RAG-10 | LOW | `data/regulatory_corpus/indian_aml_corpus.jsonl` | 147/167 regulatory passages are not human-verified; a few passages combine two sections. | Document it; human verification is out of scope for the code. | Document loading |
| RAG-11 | LOW | `eval/build_retrieval_bench_v2.py` | Labels written by the corpus authors; 5 queries share a 6-word run with a passage. | Disclose; the frozen held-out NL file is the independent check. | Harness independence |
| RAG-12 | LOW | `config/models.yaml:43` | Agent temperature 0.1, not 0, for factual grounding. | Generation knob: only after retrieval is settled (Week 7 order). | Generation |
| RAG-13 | INFO | `compliance_kb.py:44` | `vector_only` is an undocumented alias of `dense_only`. | Document it or remove it in a contract-change wave. | Contract hygiene |

## 9. Wave 1 results (measurement only; no behaviour change)

### Scope

These choices were made on 2026-12-04:
- **Model arms:** the full set (R2 and R4).
- **Query-side arms:** rule-based only, so no LLM query arms and no R7.
- **Qdrant:** our own service on 6334. The old `auditguard-qdrant-1` container from the other project was unused since 2026-11-22 and has been stopped, not removed.

### What was built

None of it changes the shipped pipeline:
- **New `retrieval` knobs** in `config/models.yaml`, validated by `RetrievalPolicy` in `src/core/policy.py`:
  - `dense_encoder`, `embedding_doc_prefix`, `reranker`, `rerank_shortlist`;
  - `abstention_signal`, `reranker_abstain_min`;
  - `dense_dim`, `dense_feature_weight`, `use_domain_concepts`, `keep_short_number_tokens`;
  - `query_filter`, `doc_family_triggers`, `decomposition.*`.
  Their defaults reproduce the shipped pipeline, and RAG-07 is fixed: the hard-coded numbers now live in config.
- **Code:**
  - `src/mcp_servers/retrieval_text.py`: features, the per-process override and splitting.
  - Separately cached bi-encoders and cross-encoders in `src/mcp_servers/neural_retrieval.py`.
  - The `--pipeline-config` harness: `eval/retrieval_eval.py` and `eval/retrieval_experiments.py`.
  - `eval/retrieval_abstention_refit.py` and `eval/retrieval_vector_parity.py`.
  - 57 arm configs in `config/experiments/retrieval/`.
- **Checks:**
  - All 4 pipelines return the same IDs and abstentions as before on all 110 queries (440/440).
  - The `SearchRegulationsInput` JSON schema the agents see is byte-identical to the previous commit.
  - `tests/test_retrieval_experiments.py` covers the knobs, the override, the metrics and the split.
- **Measurement conditions:** results are in `runs/rag_review/wave1/*.json`. Latencies are single-process CPU after warm-up, on Apple silicon, measured while the local LLM was recording smoke cassettes, so they are pessimistic.

### Results on test (44 queries), with paired 95% CIs against the shipped default (`hybrid_rrf_rerank`)

| Arm | R@1 | R@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abst F1 | p95 ms | ΔR@5 | ΔnDCG@5 | ΔMRR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| **R0 shipped default** (weighted reranker) | 0.914 | 0.919 | 0.360 | 0.828 | 0.945 | 0.883 | 1.000 | 2.0 | — | — | — |
| R4 no reranker (plain RRF) | 0.914 | 0.919 | 0.360 | 0.841 | 0.948 | 0.890 | 1.000 | 1.0 | 0 | **+0.007 [+0.001, +0.014]** | +0.002 [0, +0.007] |
| R2 no domain lexicon (plain RRF) | — | 0.938 | — | — | 0.948 | 0.898 | 1.000 | 0.7 | +0.019 [0, +0.048]¹ | +0.008 [−0.006, +0.028]¹ | 0¹ |
| R4 MiniLM-L-6, shortlist 30 | 0.857 | **0.976** | 0.389 | 0.859 | 0.929 | 0.911 | 1.000 | 233 | **+0.057 [+0.014, +0.110]** | +0.028 [−0.026, +0.085] | −0.017 [−0.091, +0.062] |
| R6 MiniLM-L-6 s30 + score abstention (0.13) | 0.857 | **0.976** | 0.389 | 0.859 | 0.929 | 0.911 | 1.000 | 269 | **+0.057 [+0.014, +0.110]** | +0.028 [−0.026, +0.085] | −0.017 [−0.091, +0.062] |
| R4 MiniLM-L-12, shortlist 15 | 0.914 | 0.933 | 0.366 | — | 0.952 | 0.891 | 1.000 | 286 | +0.014 [−0.029, +0.062] | +0.009 [−0.045, +0.063] | +0.007 [−0.057, +0.079] |
| R4 bge-reranker-v2-m3, shortlist 30 | — | 0.948 | — | — | 0.971 | 0.925 | 1.000 | **4 353** | +0.029 [−0.024, +0.086] | +0.043 [−0.003, +0.095] | +0.026 [0, +0.074] |
| R2 bge-base-en-v1.5 (hybrid) | — | 0.891 | — | — | 0.967 | 0.883 | 1.000 | 30 | — | −0.007 [−0.069, +0.052]¹ | +0.019 [−0.057, +0.095]¹ |
| R2 multilingual-e5-large (hybrid) | — | 0.924 | — | — | 0.957 | 0.903 | 1.000 | 82 | — | +0.014 [−0.034, +0.062]¹ | +0.010 [−0.038, +0.062]¹ |
| R5 decomposition on "and"/"vs" too | — | 0.862 | — | — | 0.910 | 0.844 | 1.000 | 3 | — | **−0.039 [−0.079, −0.005]** | — |
| R5 document-family filter rules | — | 0.795 | — | — | 0.836 | 0.769 | 0.857 | 1 | — | **−0.114 [−0.226, −0.024]** | — |
| R6 builtin thresholds refit on tune | 0.886 | 0.905 | 0.354 | 0.814 | 0.917 | 0.865 | 0.947 | 1 | −0.014 [−0.043, 0] | −0.018 [−0.053, 0] | −0.029 [−0.086, 0] |

¹ R2 arms are compared with plain `hybrid_rrf` (R0-hybrid_rrf), their own baseline.

### Per stage

- **R1 BM25.**
  - **Tune:** `k1=2.0, b=0.9` is best (nDCG@5 +0.031 [+0.002, +0.074]).
  - **Test:** +0.003 [0, +0.007], so it is not better → **keep `k1=1.5, b=0.75`**.
  - **Correctness:** with Lucene IDF, `rank-bm25` reproduces our scores exactly (max |Δ| 1.4e-14, 110/110 identical top-5).
  - **Tokeniser** (keep 1-character digits): no effect on either split, because no benchmark query cites a 1-digit section.
- **R2 dense encoder.**
  - No learned bi-encoder clears the rule. Inside hybrid RRF, every one lowers tune Recall@5 (0.903–0.912 vs 0.918).
  - bge-base lowers test Recall@5 (0.891).
  - Costs: bge-small ≈ 0.86 GB RSS and 7–20 s load; e5-large ≈ 3.2 GB and 29–289 s load.
  - → **keep the builtin LSA arm** as the dense half of the hybrid.
- **R3 fusion.** `rrf_k` ∈ {10, 30, 60, 100} × depth ∈ {10, 20, 40} changes the returned list on up to 12 queries, but never moves a relevant passage: every metric is identical on both splits → **keep `rrf_k 60`, depth 20** (the course default).
- **R4 reranker.**
  - The hand-weighted reranker is significantly worse than no reranker on test (and ties on tune).
  - Cross-encoders win on tune (bge-m3 significantly), but on test none raises nDCG@5 or MRR with a CI that excludes 0.
  - MiniLM-L-6 at shortlist 30 raises **Recall@5** significantly but lowers **Recall@1** (0.914 → 0.857).
  - bge-m3 fails the 300 ms p95 budget by an order of magnitude.
- **R5 query side.**
  - No benchmark query contains `;`, so today's decomposition (always on for agents) is not measured by this benchmark at all.
  - Splitting on "and"/"vs" and document-family filters both hurt significantly → **keep `;` decomposition only**.
- **R6 abstention.**
  - The refit of the builtin thresholds on tune overfits: a false abstention appears on test.
  - Cross-encoder scores separate answerable from unanswerable queries with a wide margin. For MiniLM-L-6 on tune, the highest unanswerable score is 0.037 and the lowest answerable score is 0.222; the threshold transfers to test with F1 1.0. For MiniLM-L-12 the gap is 0.019 to 0.755.
  - That makes the cross-encoder score a far more robust abstention signal than the knife-edge builtin thresholds.
- **R8 vector store.**
  - **Parity:** with all 167 vectors HNSW-indexed (`ef` 256), Qdrant v1.20.0 returns the same top-20 IDs in the same order as exact NumPy search on 110/110 queries, both for the builtin vectors (11 057-d concatenated blend, dot product) and for bge-small (384-d).
  - **Latency:** p95 is 4.6–6.6 ms in Qdrant vs < 0.3 ms in process.

### Proposed defaults for Wave 2 (awaiting approval)

| # | Item | Proposal | Evidence |
|---|---|---|---|
| D1 | Reranker | **Either** (a) `reranker: none` (plain RRF), the strict decision-rule result, **or** (b) MiniLM-L-6 cross-encoder, shortlist 30, with cross-encoder-score abstention at 0.13. | (a) is significantly better than today's weighted reranker on test and simpler. (b) raises Recall@5 significantly and satisfies the guide's cross-encoder requirement, but does not clear the nDCG/MRR rule, lowers Recall@1, sits near the latency budget, and adds torch + a model to the image. With (b), the weighted reranker remains the keyless fallback. |
| D2 | Domain lexicon | `use_domain_concepts: false` | Fitted to the benchmark (RAG-01); removing it ties on tune and is nominally better on test. |
| D3 | Dense arm | Keep builtin LSA (label it "LSA" in docs); the bi-encoder path stays opt-in. | R2. |
| D4 | BM25, fusion | Unchanged (`k1 1.5, b 0.75, rrf_k 60`, depth 20); adopt `keep_short_number_tokens: true` as a correctness fix (no measurable effect). | R1, R3. |
| D5 | Query side | Keep `;` decomposition; reject the "and"/"vs" split and family filters. | R5. |
| D6 | Abstention | Keep the builtin thresholds (or the cross-encoder signal with D1 b). | R6. |
| D7 | Vector store | Qdrant service on 127.0.0.1:6334 in `docker-compose.yml`, idempotent `scripts/ingest_corpus.py`, used when `retrieval.vector_store: qdrant`, NumPy exact search as the offline/CI path; R8 parity test. | R8. |
| D8 | Benchmark gap | Disclose that `;` decomposition is unmeasured; adding compound queries would change the golden set (not allowed here) and is left to the team. | R5. |

**Every default change alters what agents retrieve, so the C1/C2 smoke cassettes must be re-recorded once more after Wave 2** (local Qwen, about 2.5–3 h).

Wave 1 stops here, waiting for approval of D1–D8.

## 10. Waves 2 and 3: implemented defaults, tests and evidence (2026-12-04)

### Decisions

On 2026-12-04 the user approved D1 (MiniLM-L-6), D2, D4, D7 and D3/D5/D6/D8, and chose that evaluations pin a keyless profile. Final status:

| Item | Status | Evidence |
|---|---|---|
| D1 reranker | **Shipped.** `reranker: cross-encoder/ms-marco-MiniLM-L-6-v2`, `rerank_shortlist: 30`, `abstention_signal: reranker`, `reranker_abstain_min: 0.13`. | On test: R@5 0.976, nDCG@5 0.911, MRR 0.929, R@1 0.857, abstention F1 1.000, p95 153 ms (`runs/rag_review/wave2/W2.json`). On all 110 queries: R@5 0.951, abstention F1 1.000. |
| D1 fallback weights refit on tune | **Not adopted.** | The refit (bm25 0.25 → 0.12, dense 0.20 → 0.24) raised tune nDCG@5 by +0.005 (CI [+0.0004, +0.010]), but test nDCG@5 was +0.004 with CI [−0.002, +0.012], MRR −0.001 and R@5 unchanged, so it fails the decision rule (`eval/retrieval_weights_refit.py`, `runs/rag_review/wave2/weights_refit.json`). |
| D2 synonym table off | **Shipped.** `use_domain_concepts: false`. | Keyless test R@5 0.919 → 0.938. C0 and the rule engine are unchanged on all 96 dev cases (100%, no disposition changed). Held-out deterministic accuracy and false-close rate are unchanged; C0 evidence precision 0.7306 → 0.7344, so `eval/baselines/deterministic_held_out.json` was rebuilt for that one value. |
| D4 keep 1-digit tokens | **Not shipped** (`keep_short_number_tokens: false`). | It had no effect on the benchmark, but the agents' templated regulatory queries carry amounts and day counts. With 1-digit tokens, CASE-SG3-0020 and CASE-SG3-0021 (dev) retrieved `PMLR-2005-R8-P02` instead of the benign corroboration clause `RBI-KYC-2016-P35-P04`, and the rule engine moved from close_benign to request_info. |
| D4-narrow (digits only after rule/section/para/clause/chapter/recommendation) | **Not shipped** (`section_number_words: []`). | Benchmark test nDCG@5 +0.0003 [−0.003, +0.004], but the rule engine fell to 92.7% on the 96 dev cases, with 8 dispositions changed (`runs/rag_review/wave2/W2_section_digits.json`, `runs/rag_review/wave2/dev_det.py`). Digit tokens of any kind hurt agent retrieval on this corpus. |
| D3, D5, D6, D8 | As proposed. | Builtin LSA dense arm; `;` decomposition only; builtin thresholds in the keyless profile; the unmeasured decomposition gap is disclosed (§9). |
| D7 vector store | **Shipped.** | See *Vector store* below. |
| Profiles | **Shipped.** | See *Profiles* below. |
| `as_of_date` filter | **Shipped** (approved 2026-12-04). | Optional `as_of_date` (YYYY-MM-DD) on `SearchRegulationsInput`, default none, so existing calls are unchanged; passages with a later `effective_date` are excluded on every path, decomposition included. The contract models moved to `src/mcp_servers/retrieval_models.py` (re-exported; schemas otherwise byte-identical). Agents do not pass it yet. |
| R5 LLM query arms (HyDE, multi-query, step-back) | **Measured, not adopted.** | Local Qwen3.5-9B, 330 generations recorded once (`eval/cassettes/retrieval_r5_queries.jsonl`, prompts `config/prompts/retrieval_query_arms.yaml` 1.0.0), replayed. Each generated input is retrieved with the default pipeline and RRF-fused with the original; abstention comes from the original. On test against the default: HyDE nDCG@5 −0.053 [−0.099, −0.010]; multi-query −0.081 [−0.132, −0.032]; step-back −0.036 [−0.086, +0.012]. Fusion dilutes the cross-encoder's ranking, and every search would add an LLM call (`runs/rag_review/wave2/R5_llm.json`). |
| R7 agent top-k | **Deferred.** | It needs a smoke re-record per arm. |

### Vector store

- **Compose:** `docker-compose.yml` has a `qdrant` service (v1.20.0, 127.0.0.1:6334, `qdrant_data` volume, bash TCP healthcheck) and a one-shot `qdrant-ingest` job. `mcp-compliance-kb` waits for the job to finish and runs with `RETRIEVAL_VECTOR_STORE=qdrant`.
- **Code:**
  - `src/mcp_servers/vector_store.py` handles content-addressed collections, points keyed by `uuid5(passage_id)` and stale-point deletion.
  - `scripts/ingest_corpus.py` (or `make ingest-corpus`) loads the corpus; re-running it is idempotent.
  - When Qdrant is down, search falls back to NumPy with one warning, counted as `auditguard_retrieval_backend_total{component="vector_store",backend="numpy-fallback"}`.
- **End-to-end check** (temporary container): ingestion was idempotent (second run `created: false`, 167 upserted in place, 0 stale). Qdrant results equalled NumPy on 110/110 queries in both profiles. With Qdrant stopped, the fallback gave the same results on 110/110 and was counted.
- **Image:** the Dockerfile installs `[rag]` with CPU-only torch and bakes the cross-encoder into the image. Built 2026-12-04: the `mcp-compliance-kb` image is 3.09 GB (1.3 GB before; +1.8 GB for torch, sentence-transformers and the model).
- **Compose check:** `docker compose up -d mcp-compliance-kb` brought up `qdrant` (healthy), ran `qdrant-ingest` (collection created, 167 points, exit 0) and started `compliance-kb` (healthy). Over authenticated streamable HTTP, an in-domain query returned cross-encoder scores (0.999) and an off-topic query abstained. Qdrant logged one `points/query` per search, and `compliance-kb` logged no fallback.

### Profiles

- **Default:** the cross-encoder runs when the `[rag]` extra is installed.
- **`RETRIEVAL_PROFILE=keyless`:** applies the `retrieval.keyless_profile` overlay (weighted reranker, builtin abstention, NumPy search).
- **Pinned users:** `run_eval`, the replay suite and the test suite pin the keyless profile, and the run manifest records `retrieval_profile`.
- **Fallback labelling:** without `[rag]`, the default profile falls back to exactly the keyless ranking, with one warning and `auditguard_retrieval_backend_total{component="reranker",backend="weighted-fallback"}`.
- **CLI:** `make retrieval-bench` prints both profiles.

### Wave 3 tests

The tests live in `tests/test_rag_wave3.py`, `tests/test_vector_store.py` and `tests/test_retrieval_experiments.py`. They cover:
- BM25 equals `rank-bm25` with Lucene IDF;
- RRF ranks start at 1 (`rrf_k=0` does not divide by zero);
- queries and passages share one normalised space, and each passage retrieves itself;
- the query prefix goes on queries only, and the passage prefix on passages only;
- the cross-encoder scores only the RRF shortlist;
- the labelled fallbacks for a missing `[rag]` extra and for unreachable Qdrant;
- ingestion idempotency and Qdrant parity;
- adversarial cases: an injection string in a retrieved passage stays inside one escaped `<untrusted_data>` envelope, and both a forged passage ID and a real passage not retrieved in this run are rejected by Verifier v2.

The `;` decomposition is not covered by the benchmark (no query contains `;`), and HyDE was not built.

### Smoke cassettes: re-recorded on 2026-12-05

D2 and the C1 prompt 2.5.0 changed what agents see, so the C1/C2 smoke cassettes (v3 and v2) were re-recorded once with the local Qwen model, and again the same day with `openai/gpt-5-mini` when it became the default agent model. Both replay offline exactly as recorded, and the baselines in `eval/baselines/` match them. Results and caveats are in the 2026-12-05 amendment of `docs/preregistration.md`.

### Held-out NL check (run once on 2026-12-04 with the user's approval; aggregates only, no row read)

The frozen default pipeline (cross-encoder) was run once:

```bash
python -m src.cli retrieval-bench --bench eval/retrieval_held_out_nl.jsonl --report --profile default --out runs/rag_review/held_out_nl_report.md
```

| Pipeline (28 answerable queries) | R@1 | R@5 | MRR | nDCG@5 |
|---|---:|---:|---:|---:|
| bm25_only | 0.107 | 0.107 | 0.119 | 0.104 |
| dense_only | 0.036 | 0.071 | 0.062 | 0.059 |
| hybrid_rrf | 0.107 | 0.125 | 0.131 | 0.115 |
| **hybrid_rrf_rerank (default)** | 0.143 | 0.161 | 0.157 | 0.143 |

Aggregate diagnostics:
- **Label mismatch:** only 15 of the 40 labelled passage IDs exist in the current 167-passage corpus, and 13 of the 28 queries have any valid label. The file predates corpus v2's passage IDs, so it needs re-labelling against the current corpus (a human task: labelling means reading the held-out rows).
- **Restricted to the 13 queries with valid labels:** R@1 0.308, R@5 0.423, and 2 abstentions.
- **Abstention:** the default abstained on 5 of the 28 answerable queries.
- **Reading:** even on valid labels, recall on unseen natural phrasing is far below the benchmark test split (0.976). The benchmark queries were written by the corpus authors and the pipeline was tuned on them; this held-out set measures generalisation and shows a large gap. With n = 13, the estimate is wide, but the gap is not noise.

## 11. Audit Wave 2: learned encoder, compound queries, RAGAS (2026-12-05)

This section covers `docs/audit/FULL_AUDIT.md` areas 1, 2 and 8. Raw results are in `runs/rag_review/wave2_audit/`.

### Learned bi-encoder: measured, not adopted

Each encoder replaced the LSA dense arm under the current default (MiniLM-L-6 cross-encoder, shortlist 30). Arms are `config/experiments/retrieval/R2b-*.yaml`. Latency was measured on an idle machine.

| Dense arm | Tune nDCG@5 | Test R@5 | Test nDCG@5 | p95 ms | rule_engine, 96 dev cases |
|---|---:|---:|---:|---:|---:|
| **LSA (kept)** | 0.910 | 0.976 | 0.911 | 140 | **97.9%** |
| all-MiniLM-L6-v2 | 0.907 | 0.976 | 0.911 | 148 | 93.8% |
| bge-small-en-v1.5 | 0.907 | 0.967 | 0.906 | 151 | 93.8% |
| bge-m3 | 0.907 | 0.967 | 0.906 | 203 | 86.5% |

- **The retrieval rule passes.** Every encoder is within 0.02 of LSA on R@5 and nDCG@5.
- **The decisions get worse.** MiniLM and bge-small each turn the same 4 benign dev cases into `request_info`. bge-m3 does the same to 11 benign cases. There are no new false closes. C0 is unchanged, except for one bge-m3 case that timed out while the model was loading.
- **Why:** a `close_benign` worksheet must cite a relevant clause, and agents take their citations from the top results of one merged `;` query. With a bi-encoder, one topic fills all five places and the commercial-verification clause drops out, so the verifier rejects the closure.
- **Decision: keep LSA.** D4 was rejected for the same kind of flip. As a result, no Qdrant cosine collection was created. The guide's "learned embedding" item stays open.
- **Revised 2026-12-05 (project owner):** MiniLM-L6 became the default dense arm, ingested into Qdrant, accepting the measured flip above. LSA stays the keyless profile for CI and evaluations. See the 2026-12-05b amendment in `docs/preregistration.md`. The same day the silent fallbacks were removed: a missing model or an unreachable Qdrant now fails the search.

### Two findings about the default profile

Evaluations and CI use the keyless profile, so they do not show these.

- **The cross-encoder default also loses cases.** On dev, the keyless profile scores 100% for both deterministic modes. The default profile scores 99.0% (C0) and 97.9% (rule_engine), through the same citation effect.
- **Agent queries miss the latency target.** Agents always send `;` queries, and each one runs several cross-encoder searches: p95 is 528 ms against a 300 ms target. The earlier 153 ms figure was for single queries.

A likely fix for both is to keep the best passage of each sub-query and run the cross-encoder once. It needs the compound labels below to be measured, so it was not made.

### Compound queries: waiting for labels

- `eval/retrieval_bench_compound_draft.jsonl` holds 24 `;`-joined queries written from the corpus outline, with no machine-written labels.
- Decomposition changes the top-5 on 12 of the 24. Which version is better is unknown until a person labels them.
- After labelling, measure on/off with:

```bash
python -m eval.retrieval_eval --bench eval/retrieval_bench_compound_draft.jsonl \
  --baseline config/experiments/retrieval/R5b-decomposition-off.yaml \
  --pipeline-config config/experiments/retrieval/R5b-decomposition-on.yaml
```

- The harness refuses a file that still has unlabelled rows.

### Citations per mode

`tests/test_citations_per_mode.py` checks that every worksheet citation was retrieved in that run, for C0, rule_engine, C1 and C2. In the LLM modes the scripted model insists on citing a real passage it never retrieved, and the citation never reaches the worksheet.

### RAGAS LLM metrics: not calibrated, do not quote

`python -m eval.ragas_llm --mode replay` scores the 20 smoke worksheets (10 dev cases in C1 and C2) with the `google/gemini-3.1-flash-lite` judge. The cassette is `eval/cassettes/ragas_smoke.jsonl`. The worksheets are from the 2026-12-05 `gpt-5-mini` smoke recording.

| Mode | Faithfulness | Same answer, another case's evidence (control) | Answer relevancy |
|---|---:|---:|---:|
| C1 | 0.88 | 0.16 | 0.31 |
| C2 | 0.40 | 0.03 | 0.33 |

- The control is much lower, so the judge does react to the evidence. One C2 case (`ALT-SG3-D0009`) scored no higher on its own evidence than on the control.
- C2 scores lower than C1. A likely reason, not checked: the C2 reporter writes from the specialists' summaries, so many of its statements are not in the raw tool output used as context.
- Answer relevancy is low for every worksheet, because it compares a generated question with a fixed one. It does not separate good answers from bad ones here.
- The judge has no human calibration yet (`docs/audit/HUMAN_TASKS.md`).
