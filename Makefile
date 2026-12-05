# AuditGuard v3 CI, Replay, Evaluation & Run Targets (`make verify`, `make replay`, `make start`, `make stop`, ...).

.PHONY: verify eval-gate replay report reports retrieval-bench ingest-corpus data data-v3 graphs experiment-log eval-e1 eval-e2 eval-e3 eval-e4 start stop start-local stop-local start-tracing stop-tracing alert-tests catalogue

PYTHON ?= python

verify:
	$(PYTHON) -m ruff check src/ eval/ data/generator_v2/ data/generator_v3/ data/regulatory_corpus/ data/synthetic_generator.py tests/ scripts/ --select E,F,B,S,DTZ,BLE,T20,C901
	$(PYTHON) -m mypy src/ --strict
	$(PYTHON) -m pytest tests/ -q
	$(PYTHON) -m eval.verify_gates

# CI accuracy floor (audit AG-20): offline dev split, fails if rule_engine, C1 or C2 drops below MIN_ACCURACY.
# Stays on the legacy golden_v2 dev split: on golden_v3_sg dev, escalating every case already scores 0.50, so a 0.45
# floor would not catch a regression there.
MIN_ACCURACY ?= 0.45
eval-gate:
	$(PYTHON) -m eval.run_eval --config E1 --split v2_dev --repeats 1 --llm offline --min-accuracy $(MIN_ACCURACY) --run-id ci_dev_floor

replay:
	$(PYTHON) -m eval.run_replay_suite

report:
	$(PYTHON) -m eval.report
	$(PYTHON) -m src.cli retrieval-bench --report

# Retrieval benchmark on the one shipped pipeline (MiniLM in Qdrant + cross-encoder) and its single-arm baselines.
retrieval-bench:
	$(PYTHON) -m src.cli retrieval-bench --report

# AML Investigation Disposition Reports for every investigation in the local DB (runs/ is git-ignored).
reports:
	$(PYTHON) -m src.cli reports export --all --format html --out runs/reports

# Load the corpus into a Qdrant server (idempotent). Compose runs this as the qdrant-ingest service; the embedded
# default (QDRANT_URL=:memory:) is filled by compliance-kb itself.
ingest-corpus:
	$(PYTHON) scripts/ingest_corpus.py

data:
	$(PYTHON) -m data.synthetic_generator
	$(PYTHON) -m data.generator_v2.build --seed 42
	$(PYTHON) -m data.regulatory_corpus.build_corpus_v2
	$(PYTHON) -m eval.build_retrieval_bench_v2
	$(PYTHON) -m eval.build_red_team_v2

# Primary dataset golden_v3_sg: re-import the handover workbooks (data/*.xlsx, never committed) into case JSON.
data-v3:
	$(PYTHON) -m data.generator_v3.import_xlsx

eval-e1:
	$(PYTHON) -m eval.run_eval --config E1

eval-e2:
	$(PYTHON) -m eval.run_eval --config E2

eval-e3:
	$(PYTHON) -m eval.run_eval --config E3

eval-e4:
	$(PYTHON) -m eval.run_eval --config E4

# Full Docker Compose stack (project auditguard-v3); waits until the API is healthy.
start:
	scripts/start.sh

stop:
	scripts/stop.sh

# promtool: rule syntax, and every alert fires on its failure and stays silent on healthy traffic.
PROMTOOL = docker run --rm -v "$(CURDIR)/monitoring:/m:ro" -w /m --entrypoint promtool prom/prometheus:v3.2.1
alert-tests:
	$(PROMTOOL) check rules alerts.yml
	$(PROMTOOL) test rules alerts_test.yml

# API + workbench from the local venv only (SQLite, in-process MCP); PORT=8000 by default.
start-local:
	scripts/start.sh --local

stop-local:
	scripts/stop.sh --local

# Self-hosted Langfuse for traces (audit area 10), beside the stack; then TRACING_EXPORTER=otlp in .env.
start-tracing:
	docker compose -f docker-compose.yml -f docker-compose.tracing.yml --profile tracing up -d

stop-tracing:
	docker compose -f docker-compose.yml -f docker-compose.tracing.yml --profile tracing stop \
		langfuse-web langfuse-worker langfuse-db langfuse-clickhouse langfuse-redis langfuse-minio

catalogue:
	$(PYTHON) -m eval.tool_catalogue

graphs:
	$(PYTHON) -m eval.graph_export

experiment-log:
	$(PYTHON) -m eval.experiment_log
