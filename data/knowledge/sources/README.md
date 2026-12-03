# Knowledge sources for compliance-kb

Files in this folder are ingested into the published knowledge base by:

```bash
python -m src.cli kb ingest
```

That needs the Qdrant store (`AUDITGUARD_KB_STORE=qdrant`, or `retrieval.kb.store: qdrant` in `config/models.yaml`). Under Docker Compose, the one-shot `kb-init` service runs it before the API and the compliance-kb server start. Check the result with `python -m src.cli kb status` and `python -m src.cli kb validate`.

Adding a file here changes nothing until `kb ingest` runs. A run publishes a new version only when every source is valid; otherwise the current version keeps serving. The JSON report (printed, and appended to `data/kb/ingestion_runs.jsonl`) lists every document's chunk count, its quarantined chunks, its exempted chunks and its chunks without a category.

## Do not commit third-party documents

Official documents (RBI, FIU-IND, PML Rules, FATF) are not redistributed in this repository. Git ignores everything in this folder except this README and the `*.meta.yaml` sidecars. Record where each file came from in its sidecar; `sha256` lets the next person verify that they downloaded the same bytes.

## Formats

| `format` | Files | Parser | What a citation points to |
|---|---|---|---|
| `pdf` | `.pdf` | `pypdf` (`[kb]` extra), text layer only | `p. 12` |
| `html` | `.html`, `.htm` | standard library `html.parser`; tables kept as rows | heading path, `#anchor · block n` |
| `txt` | `.txt` | standard library | `lines a-b` |
| `md` | `.md`, `.markdown` | standard library (ATX headings, fenced code, pipe tables) | heading path, `lines a-b` |
| `csv` | `.csv` | standard library | `row n` (file row; the header is row 1) |
| `json` | `.json` | standard library | JSON Pointer, e.g. `/rules/2` |
| `xml` | `.xml` | standard library; any DOCTYPE/ENTITY declaration is refused | element path, e.g. `/act/rule[3]/text[1]` |
| `docx` | `.docx` | standard library (`zipfile` + XML) | heading path, `¶n`, `table t row r` |
| `xlsx` | `.xlsx` | standard library; cached cell values, formulas are not evaluated | `Sheet!A5:F5` |
| `pptx` | `.pptx` | standard library | `slide n` |
| `jsonl_passages` | `.jsonl` | pre-chunked passages that keep their own `passage_id` | the record's own clause |

Rejected with a named error: scanned PDFs (`NEEDS_OCR`), encrypted files (`ENCRYPTED_DOCUMENT`), legacy `.doc/.xls/.ppt` and password-protected Office files (`UNSUPPORTED_LEGACY_FORMAT`), macro-enabled files or packages with a VBA project (`MACRO_CONTENT_REJECTED`), an extension that does not match the bytes or the sidecar (`FORMAT_MISMATCH`), oversized or over-deep input (`FILE_TOO_LARGE`, `TOO_MANY_PAGES`, `TOO_MANY_ROWS`, `ARCHIVE_TOO_LARGE`, `JSON_TOO_DEEP`), non-UTF-8 text (`INVALID_ENCODING`). Limits live in `config/models.yaml` (`retrieval.kb`). Not extracted: OCR text, Word text boxes, footnotes, comments, headers/footers, charts, merged-cell spans.

## Chunks and citation IDs

A heading starts a new section, and chunks never cross a heading. A paragraph that opens with a clause marker (`Section 12A`, `Rule 3(1)(D)`, `Paragraph 38`, or a numbered `38.`) starts its own chunk, so a numbered clause is one chunk. Other text is packed into windows of about 300 words (never above 350). Table rows are grouped under their header, which is repeated at the top of each chunk.

Each chunk is cited as `KB-{doc_key}-{TOKEN}-{NN}`, for example `KB-RBIKYCMD2016-P38-01` (the clause), `KB-PMLR2005-PG12-01` (page 12, when no clause was found) or `KB-RBIKYCMD2016-SEC04-02` (section 4). These IDs pass the verifier's citation rules.

## Sidecar: `<file>.meta.yaml`

Every source file needs a sidecar with the same name plus `.meta.yaml`. A file without one is reported as `MISSING_METADATA`, and nothing is published.

| Field | Required | Meaning |
|---|---|---|
| `doc_key` | yes | Stable document key, uppercase letters and digits (2–40), e.g. `RBIKYCMD2016` |
| `format` | yes | One of the formats above |
| `title` | yes | Document title (shown in every citation's title) |
| `source_type` | yes | `regulatory` or `internal`; `mixed` only for team-authored `jsonl_passages` corpora |
| `category` | no | Verifier category for every chunk; must be a typology category (`src/typology_registry.py`) |
| `section_categories` | no | `{regex: category}`, searched in "heading path › clause"; the first match wins over `category` |
| `authority`, `source_url`, `retrieved_on` | no | Where the file came from, and when (`retrieved_on` becomes the passage's retrieval date) |
| `effective_from`, `effective_to`, `version` | no | Validity and version (`effective_from` becomes the passage's effective date) |
| `sha256` | no | SHA-256 of the file; ingestion fails with `SOURCE_HASH_MISMATCH` if the file differs. Text formats are hashed with LF line endings |
| `screening_exemptions` | no | Chunk IDs a person reviewed and allowed although the injection screen flagged them |
| `allow_injection_phrases` | no | Whole-source opt-out for `internal`/`mixed` sources that quote attacks on purpose (refused for `regulatory`) |
| `withdrawn` | no | `true` withdraws every chunk of the source (kept for audit, never served) |
| `notes` | no | Free text |

A chunk with no category can still be retrieved, but citing it fails the verifier's relevance check, which is intended: nobody has said what it is relevant to.

Every chunk is screened for prompt injection. A flagged chunk is stored but quarantined: it is never searched, returned or accepted as a citation. To publish it, a person adds its ID to `screening_exemptions`. Because quarantine works per chunk, an injected sentence also withholds the text that shares its chunk.

## Updates, deletions and rollback

Every `kb ingest` compares the sources with what is published and writes the result as a new version. Nothing published is ever overwritten in place.

| You do | What happens |
|---|---|
| Nothing changed | The run reports `unchanged`; no new version |
| Edit a file | Unchanged chunks keep their IDs. A chunk whose text changed gets a new ID `<old ID>-R2` (then `-R3`, …), and the old ID becomes `superseded` with `superseded_by` pointing at the new one. A `KB-` ID therefore always means one exact text. Changing the text back reactivates the earlier ID |
| Edit only the sidecar (dates, category, title) | A new version with the new metadata; IDs are unchanged |
| Delete the file and its sidecar | Its chunks become `withdrawn` |
| Set `withdrawn: true` in the sidecar | The same, for a source that is always discovered (the legacy corpus) |
| Pass `effective_to` | From the day after that date, its chunks are no longer served (`CLAUSE_EXPIRED`); no re-ingest needed |
| Put the same file under two sidecars | Indexed once; the second is reported as `duplicate_of` |

Superseded, withdrawn and expired chunks stay in the knowledge base for audit. They are never searched or accepted as citations, and `get_clause_by_id` returns them as an error (`CLAUSE_SUPERSEDED`, `CLAUSE_WITHDRAWN`, `CLAUSE_EXPIRED`) that includes the historical text, so an agent cannot cite them but a reviewer can read them. Quarantined chunks return `CLAUSE_QUARANTINED` without their text.

Passage IDs in a `jsonl_passages` source (the legacy corpus) are managed by the corpus's author: when such a record's text changes, its ID points at the new text and the old text is kept as superseded history.

A `screening_exemptions` entry covers one chunk ID. If that chunk's text changes and it gets a `-R` ID, it is quarantined again until a person reviews the new text.

A run that would leave nothing to serve (for example, every source withdrawn) is refused with `KB_EMPTY`.

```bash
python -m src.cli kb rollback               # re-publish the newest older version
python -m src.cli kb rollback --to compliance_kb__v3
python -m src.cli kb gc --keep 3            # delete older versions; the published one is always kept
```

After each publish, versions older than the newest three are deleted automatically. Ingest, rollback and gc take a lock file (`data/kb/ingest.lock`), so only one writer runs at a time (`KB_INGEST_LOCKED`); a lock older than an hour is treated as abandoned. Each run, rollback and gc is appended to the audit log.

## Official sources waiting for their file

These sidecars are committed and ready; `python -m src.cli kb status` lists the ones whose file is still missing (`pending_sources`). For each: open `source_url` (two are landing pages that link to the PDF), check the licence allows local use, save the file under exactly this name, fill `retrieved_on`, `version` and `sha256` in the sidecar, then run `kb ingest` and `kb validate`.

| File to save here | Source | Notes |
|---|---|---|
| `rbi_kyc_master_direction_2016.html` | rbi.org.in, Master Direction KYC | Save the HTML page (tables are kept from HTML) |
| `rbi_payment_aggregator_guidelines_2020.html` | rbi.org.in, notification 11822 | |
| `pml_rules_2005.pdf` | fiuindia.gov.in | |
| `pmla_2002.pdf` | indiacode.nic.in, handle 2036 | Landing page: download the Act PDF |
| `chit_funds_act_1982.pdf` | indiacode.nic.in, handle 1798 | Landing page: download the Act PDF |
| `fatf_recommendations.pdf` | fatf-gafi.org | Publication page: download the current PDF |
| `fiu_ind_alert_indicators.pdf` | fiuindia.gov.in | May not be public; leave it out if so |

Check each sidecar's `section_categories` against the real headings after the first ingest (`kb status` and the report's `uncategorised` counts); adjust the patterns, not the text. The order of measurements afterwards (neural decision, benchmark v3, table ablation, held-out set) is fixed in `docs/preregistration.md` (amendment 2026-12-03c). Benchmark v3 labelling: `python -m eval.build_retrieval_bench_v3 template | candidates | merge`.

The committed legacy corpus is registered by `data/regulatory_corpus/indian_aml_corpus.jsonl.meta.yaml` (it lives outside this folder and is always ingested).
