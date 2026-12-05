# Metrics, dashboards and alerts

`make start` brings up Prometheus, Grafana (dashboards and alert rules provisioned) and Loki with the application.

| What | Where |
|---|---|
| Grafana: fleet overview | <http://127.0.0.1:3001/d/auditguard-aml-main> (user `admin`, password `GRAFANA_ADMIN_PASSWORD` in `.env`) |
| Grafana: one case | <http://127.0.0.1:3001/d/auditguard-case> (enter the `thr-...` id) |
| Alert rules with runbook lines | Grafana → Alerting → Alert rules, or <http://127.0.0.1:9090/alerts> |
| Traces (optional) | `make start-tracing`, see [tracing.md](tracing.md) |

## How values are recorded

Most metrics are written when a trace span ends (`src/observability/case_metrics.py`), so the panels, the trace and the `BudgetLedger` read the same numbers. Labels are low-cardinality. No case, thread, alert or customer id is a Prometheus label. A single case is followed through Loki, where `thread_id` is a JSON field, and through its trace.

## Metrics, panels and tests

Panels are on the fleet overview. Tests are in `tests/test_metrics.py`.

| Area | Metric | Panel | Test |
|---|---|---|---|
| Cost | `auditguard_llm_cost_usd_total{model,role,mode}`, `auditguard_llm_tokens_total{model,role,direction}`, `auditguard_case_cost_usd{mode}` | Cost row | `test_case_cost_and_tokens_equal_the_budget_ledger_and_the_trace` |
| Latency | `auditguard_investigation_latency_seconds{mode}`, `auditguard_llm_latency_seconds{model,role}`, `auditguard_tool_latency_seconds{server,tool}`, `auditguard_retrieval_latency_seconds{backend}`, `auditguard_first_sse_event_seconds` | Investigation latency, LLM and Tools rows | `test_dashboard_percentiles_match_the_evaluation_report`, `test_retrieval_latency_is_labelled_by_ranking_backend` |
| LLM errors | `auditguard_llm_errors_total{model,reason}` | LLM errors by reason | `test_llm_failures_are_counted_by_reason`, `test_truncated_and_invalid_llm_output_are_errors_too` |
| Tool errors | `auditguard_tool_errors_total{server,tool,reason}` | Tool errors by reason | `test_a_stopped_mcp_server_raises_the_tool_error_counter`, `test_hook_denials_are_kept_apart_from_failures_...` |
| Outcomes | `auditguard_investigations_total{mode,disposition,outcome}` | Investigations by outcome, Runs without their LLM, Cases stopped by budget | `test_offline_fallback_is_its_own_outcome_never_completed`, `test_failed_and_timed_out_runs_are_counted` |
| Guardrails | `auditguard_guardrail_events_total{layer,decision}`, `auditguard_verifier_checks_total{check,status}` | Safety controls row | `test_hook_denials_...`, `test_nodes_transitions_and_verifier_checks_...` |
| Human gate | `auditguard_approvals_total{action}`, `auditguard_pending_approvals`, `auditguard_oldest_pending_approval_seconds` | Now row, Human gate actions | `test_approvals_are_counted_and_the_case_shows_its_graph_path` |
| Agent graph | `auditguard_graph_node_runs_total{mode,node,status}`, `auditguard_graph_transitions_total{mode,source,target}` | Agent graph row (node graph) | `test_nodes_transitions_and_verifier_checks_...` |
| Retrieval | `auditguard_retrieval_backend_total{component,backend}` | Retrieval backend used | `test_mcp_servers_expose_metrics_under_the_scrape_token` |

Reading the outcomes:

- **`offline_fallback`**: a C1 or C2 run that used the deterministic fallback because no LLM was available. It is never counted as `completed`.
- **`budget_exhausted`**: the cost, tool or turn budget ended the run.
- **`failed`**: the run crashed, its worksheet failed verification, or the LLM never produced a worksheet the verifier accepted. In the last case the reviewer still gets a `request_info` draft.
- **Local models cost USD 0.** Read the token panel next to the cost panel.

In the workbench, "Path through the agent graph" shows the nodes one case really ran, with replans and the human gate highlighted. The compiled graphs are drawn in [graphs/](graphs/).

## Alerts

There are 13 rules in `monitoring/alerts.yml`, each with a severity and a runbook line. Thresholds live in `config/alerts.yaml`. The API exports them as `auditguard_alert_threshold{name}` and the rules compare against that gauge, so restart the API after a change. The cost alerts stay idle with local models.

`make alert-tests` runs `promtool` (through Docker, also in CI): every alert fires on its failure and stays silent on healthy traffic.

A live check, also used in the demo: `docker compose stop mcp-compliance-kb`. `ScrapeTargetDown` fires after about a minute, and `MCPRepeatedFailures` after several failed calls. Captured: [alert_mcp_server_down.png](audit/evidence/alert_mcp_server_down.png).

## Scraping

Prometheus reads `/metrics` on the API and on each of the four MCP servers. Retrieval metrics come from the compliance-kb process. Set `METRICS_TOKEN` in `.env` (`python scripts/init_env.py` generates one) to require it as a bearer token. Without it, only hosts on private networks may read metrics.
