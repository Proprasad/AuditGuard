# Traces

Every investigation produces one trace: the run, each graph node, each LLM call and each tool call. Traces are always created, so every run has a trace id. Sending them to a backend is optional.

Code: `src/observability/tracing.py` (OpenTelemetry). Tests: `tests/test_tracing.py`.

## Span tree

| Span | Created in | Main attributes |
|---|---|---|
| `run` (first phase), `resume`, `approval` | `run_graph`, `_resume_human_gate` (`src/agent/graph.py`) | `thread_id`, `mode`, `llm_mode` (`none`, `live`, `record`, `replay`, `injected`), `correlation_id`; tags include `replay` for replay runs |
| `node <name>` | the node wrapper `_wrap`, `human_gate`, `commit_disposition` | `node`, `mode`, `auditguard.status` (`ok`, `error`, `interrupted` at the approval pause) |
| `llm <role>` | `LLMClient.chat` and `_traced_post` (`src/agent/llm_client.py`: narrative, `chat_json`, ping) | model, agent role, prompt agent and version, temperature, seed, max tokens, input and output tokens, cost (exact `Decimal` string), latency, retries, finish reason, `llm.truncated` for `length`, cassette key, the redacted messages and output |
| `tool <server>.<tool>` | `GuardedToolbox.call` | role, redacted arguments, status (`ok`, `denied`, `budget_exceeded`, `error`, `withheld`), reason, hook decision, result size, passage ids from `search_regulations`, one `guardrail` event per post-hook flag |
| `mcp <server>.<tool>` | `call_mcp_tool` | transport (`inprocess`, `http`, `stdio`), MCP status, latency |

- **The approval pause.** The run pauses at `human_gate` and its node span ends as `interrupted`. When a reviewer approves, the `approval` span joins the same trace, as a child of the original `run` span.
- **Where the trace id is recorded.** It is stored in the `trace_links` table and returned by `GET /api/v1/investigations/{thread_id}/state` (`trace_id`, `trace_url`). It is also added to every Loki record (`trace_id`) and to every transcript row.
- **Joining the stores.** `thread_id` is on the trace, the Loki records, the SSE events and the audit log, so one id joins all of them.

## Redaction

Every payload attribute passes `redact_payload` (`src/observability/redaction.py`) before export:

- Secrets (tokens, passwords, API keys, approval tokens) are masked.
- Personal fields are masked: `full_name`, `entity_name`, `kyc_notes`, `memo_text`, `customer_id`, and analyst notes. This applies both as dict keys and where tool output quotes them as JSON inside message text.
- In all text:
  - account ids are masked (`ACC-***1042`), and so are customer ids;
  - PAN, phone and Aadhaar numbers are masked;
  - JWTs are masked.

Reasoning text (rationales, hypotheses) is kept, since that is what a trace is for.

A personal name written in free prose, rather than in a named field, is not detected (there is no NER).

Run transcripts (`runs/<run_id>/transcripts.jsonl`) use the same redaction. Cassette keys are not affected:

- the key is computed from the exact request before redaction;
- the cassette file still stores the exact request.

`tests/test_tracing.py` checks both.

## Backend: self-hosted Langfuse

```bash
python scripts/init_env.py           # generates LANGFUSE_* keys and passwords in .env
make start-tracing                   # docker-compose.tracing.yml: Langfuse web + worker and its own stores
# in .env: TRACING_EXPORTER=otlp, then restart the API (make start, or make start-local for the venv API)
```

- **Export.** Spans go over OTLP/HTTP to `TRACING_OTLP_ENDPOINT`:
  - inside Compose: `http://langfuse-web:3000/api/public/otel/v1/traces`;
  - on the host: `http://127.0.0.1:3000/...`.

  The project's public and secret keys are sent as Basic auth. Langfuse creates that project headless from the same `.env` values.
- **UI.** `http://localhost:3000`; the user is `LANGFUSE_INIT_USER_EMAIL` / `LANGFUSE_INIT_USER_PASSWORD`. The workbench case header shows a "Trace" link (`TRACING_UI_TRACE_URL`).
- **Why a separate overlay.** Langfuse needs Postgres, ClickHouse, Redis and MinIO. They live in `docker-compose.tracing.yml` so AuditGuard's own stack stays SQLite-only.
- **Dependencies.** The exporter is in the `[observability]` extra; the Docker image installs it.

## When the backend is down

Export runs in a background batch processor. A failed export:
- increments `auditguard_trace_export_errors_total{exporter}`;
- logs a warning.

The investigation continues. If `TRACING_EXPORTER=otlp` is set without the `[observability]` extra, the counter also rises and a warning says so.
