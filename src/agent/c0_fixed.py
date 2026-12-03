"""
AuditGuard C0 - Fair Fixed Deterministic Workflow Baseline (`src/agent/c0_fixed.py`).

Topology: `START -> gather_evidence -> draft -> human_gate(interrupt) -> commit_disposition -> END`
Fair v3 baseline (`docs/AGENT_GUIDE.md` §4 Phase 2.5):
  * One fixed scan window from `config/models.yaml` `c0_fixed` (30 days / 4 hops since the 2026-11-30 tuning)
  * KYC + commercial registry checks (`get_kyc_profile` + `check_commercial_registry`) for `root`
    and up to `c0_fixed.max_counterparties` counterparties
  * Three-way fixed decision rule capable of outputting `escalate_str`, `close_benign`, and `request_info`
    (a root whose own registration is expired, revoked, suspended or contradicts its KYC defers to request_info)
  * Zero replanning, zero LLM calls (`tokens_used=0`, `cost_usd=0`), identical `GuardedToolbox` & verifier
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Optional

from src.agent.drafting import draft_and_verify, missing_evidence_sentence, security_notes
from src.agent.gathering import build_case_regulatory_queries
from src.agent.nodes import RunContext, assess_state_evidence
from src.agent.planning import sync_budget, tool_error_notes
from src.agent.telemetry import agent_status, compute_network_flow_summary, step_status
from src.agent.tooling import GuardedToolbox, is_error
from src.core.adapters import flow_paths_from_result, graph_tx_payload, is_registered, kyc_summaries
from src.core.canonical import to_confidence
from src.core.corroboration import root_registry_issue
from src.db.database import utc_now_iso
from src.guardrails.guardrails import unwrap_untrusted_data
from src.models import (
    Alert,
    DispositionDecision,
    FundFlowPath,
    GraphParams,
    Hypothesis,
    HypothesisLabel,
    InvestigationState,
)
from src.typology_registry import typology_registry

ROLE = "c0_fixed"


def _err(result: dict[str, Any]) -> str:
    return str(result.get("error_code") or result.get("error"))


def _c0_graph_params(ctx: RunContext) -> GraphParams:
    gb, c0 = ctx.policy.graph_bounds, ctx.policy.c0_fixed
    return GraphParams(
        time_window_days=min(gb.time_window_days.max, max(gb.time_window_days.min, c0.window_days)),
        max_hops=min(gb.max_hops.max, max(gb.max_hops.min, c0.max_hops)),
        amount_tolerance=gb.amount_tolerance.default,
        min_intermediaries=gb.min_intermediaries.default,
    )


def _select_c0_accounts(
    root: str, txs: list[dict[str, Any]], paths: list[FundFlowPath], network: list[str], max_counterparties: int
) -> list[str]:
    terminals = [p.nodes[-1] for p in paths if len(p.nodes) >= 2 and p.nodes[-1] != root]
    outbound = [
        str(t["receiver_account"])
        for t in txs
        if t.get("sender_account") == root and t.get("receiver_account") and t["receiver_account"] != root
    ]
    counterparties = list(dict.fromkeys([*terminals, *outbound, *(a for a in network if a != root)]))
    return [root, *counterparties[:max_counterparties]]


async def _profile_c0_accounts(
    ctx: RunContext,
    box: GuardedToolbox,
    targets: list[str],
    registry: dict[str, Any],
    degraded: list[str],
) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    max_calls = ctx.policy.budgets.max_tool_calls
    for acc in targets:
        # Reserve 2 slots: 1 for `search_regulations` + 1 exit slot for `draft_disposition_report`
        if ctx.ledger.calls_used + 2 > max_calls - 1:
            break
        kyc = await box.call("bank-records", "get_kyc_profile", {"account_id": acc})
        if is_error(kyc):
            degraded.append(f"KYC unavailable for {acc}: {_err(kyc)}")
            continue
        registry[str(kyc.get("evidence_id") or f"KYC-{acc}")] = kyc
        if ctx.ledger.calls_used + 2 <= max_calls - 1:
            reg = await box.call(
                "bank-records",
                "check_commercial_registry",
                {"entity_name": unwrap_untrusted_data(str(kyc.get("entity_name", acc))), "account_id": acc},
            )
            if is_error(reg):
                degraded.append(f"Commercial registry unavailable for {acc}: {_err(reg)}")
            elif reg.get("evidence_id"):
                registry[str(reg["evidence_id"])] = reg
                kyc["registry_check"] = reg
        profiles.append(kyc)
    return profiles


async def _enrich_c0_conservation(
    ctx: RunContext,
    box: GuardedToolbox,
    graph: dict[str, Any],
    paths: list[FundFlowPath],
    params: GraphParams,
    registry: dict[str, Any],
    calc_log: list[dict[str, Any]],
) -> None:
    multi = [p for p in paths if p.hop_count >= 2]
    if multi and ctx.ledger.calls_used + 2 <= ctx.policy.budgets.max_tool_calls - 1:
        cons = await box.call(
            "graph-engine",
            "compute_flow_conservation",
            {
                "paths": [p.model_dump(mode="json") for p in multi[:10]],
                "amount_tolerance": str(params.amount_tolerance),
            },
        )
        if not is_error(cons):
            cons_key = f"{graph['calc_id']}-CONS"
            registry[cons_key] = cons
            calc_log.append({"calc_id": cons_key, **cons})


async def scan_node(state: InvestigationState, ctx: RunContext) -> dict[str, Any]:
    t0 = time.perf_counter()
    box = ctx.box("primary")
    params = _c0_graph_params(ctx)
    registry: dict[str, Any] = dict(state.evidence_registry)
    degraded: list[str] = list(state.degraded_evidence)

    alert_ctx = await box.call("bank-records", "get_alert_context", {"alert_id": state.alert.alert_id})
    txs = [] if is_error(alert_ctx) else alert_ctx.get("transactions", [])
    root = state.alert.root_account if is_error(alert_ctx) else alert_ctx.get("root_account", state.alert.root_account)
    network = (
        list(state.alert.network_accounts)
        if is_error(alert_ctx)
        else list(alert_ctx.get("network_accounts", state.alert.network_accounts))
    )
    if is_error(alert_ctx):
        degraded.append(f"Alert context unavailable: {_err(alert_ctx)}")
    registry.update({t["tx_id"]: t for t in txs if t.get("tx_id")})

    graph = await box.call(
        "graph-engine",
        "find_candidate_fund_flows",
        {"root_account": root, "transactions": graph_tx_payload(txs), **params.model_dump()},
    )
    paths: list[FundFlowPath] = []
    calc_log = list(state.calc_log)
    if is_error(graph):
        degraded.append(f"Graph analysis unavailable: {_err(graph)}")
    else:
        paths = flow_paths_from_result(graph, limit=10)
        registry[graph["calc_id"]] = graph.get("graph_stats", {})
        registry.update({p.path_id: p.model_dump(mode="json") for p in paths})
        await _enrich_c0_conservation(ctx, box, graph, paths, params, registry, calc_log)

    targets = _select_c0_accounts(root, txs, paths, network, ctx.policy.c0_fixed.max_counterparties)
    profiles = await _profile_c0_accounts(ctx, box, targets, registry, degraded)

    clauses: list[dict[str, Any]] = []
    if ctx.ledger.calls_used + 1 <= ctx.policy.budgets.max_tool_calls - 1:
        case_queries = build_case_regulatory_queries(state.alert, paths, profiles, degraded)
        reg = await box.call(
            "compliance-kb",
            "search_regulations",
            {"query": " ; ".join(case_queries[:2]), "top_k": 3, "decompose": True},
        )
        if is_error(reg):
            degraded.append(f"Regulatory retrieval unavailable: {_err(reg)}")
        else:
            clauses = [c for c in reg.get("clauses", []) if isinstance(c, dict) and c.get("clause_id")]
    registry.update({c["clause_id"]: c for c in clauses})
    snippets = [f"[{c['clause_id']}] {c.get('title', '')}: {c.get('text', '')}" for c in clauses]
    degraded = sorted({*degraded, *security_notes(box)})
    ctx.timings["scan_ms"] = (time.perf_counter() - t0) * 1000
    cap = ctx.policy.budgets.max_cost_usd_per_case
    return {
        "transactions": txs,
        "fund_flow_paths": paths,
        "kyc_profiles": profiles,
        "regulatory_clauses": clauses,
        "regulatory_snippets": snippets,
        "evidence_registry": registry,
        "calc_log": calc_log,
        "degraded_evidence": degraded,
        "current_node": "gather_evidence",
        "current_step": state.current_step + 1,
        "tool_calls_used": ctx.ledger.calls_used,
        "total_tokens_used": 0,
        "estimated_cost_usd": Decimal("0"),
        "budget_remaining_usd": cap,
    }


def _c0_three_way_decision(
    state: InvestigationState, ctx: RunContext, params: GraphParams, degraded: list[str]
) -> tuple[DispositionDecision, Decimal, str]:
    window = f"{params.time_window_days}d/{params.max_hops}-hop"
    critical_fail = (not state.transactions and bool(degraded)) or any(
        d.startswith(("Alert context unavailable:", "Graph analysis unavailable:", "Prompt-injection"))
        for d in degraded
    )
    if critical_fail:
        return (
            DispositionDecision.REQUEST_INFO,
            ctx.policy.scoring.c0_request_info_confidence,
            f"C0 Fair Baseline: incomplete or degraded evidence in fixed {window} scan.",
        )

    multi_hop = [p for p in state.fund_flow_paths if p.hop_count >= 2]
    root_kyc = state.kyc_profiles[0] if state.kyc_profiles else {}
    counterparties = state.kyc_profiles[1:]
    any_pep = any(bool(k.get("pep_flag")) for k in state.kyc_profiles)
    if any(bool(k.get("sanctions_flag")) for k in state.kyc_profiles):
        return (
            DispositionDecision.ESCALATE_STR,
            ctx.policy.scoring.c0_sanctions_confidence,
            f"C0 Fair Baseline: positive sanctions watchlist flag detected in fixed {window} KYC scan.",
        )
    if any_pep and not multi_hop:
        return (
            DispositionDecision.REQUEST_INFO,
            ctx.policy.scoring.c0_request_info_confidence,
            f"C0 Fair Baseline: PEP flag detected in fixed {window} scan; Enhanced Due Diligence required.",
        )
    corr, missing = assess_state_evidence(state, ctx.policy, degraded=degraded)
    if missing.pending_documents:
        return (
            DispositionDecision.REQUEST_INFO,
            ctx.policy.scoring.c0_request_info_confidence,
            f"C0 Fair Baseline: KYC file records outstanding evidence ({missing.pending_documents[0]}).",
        )
    if root_registry_issue(state.alert.root_account, missing):
        return (
            DispositionDecision.REQUEST_INFO,
            ctx.policy.scoring.c0_request_info_confidence,
            f"C0 Fair Baseline: root commercial registration is stale or conflicts with KYC in fixed {window} scan.",
        )
    root_reg = is_registered(root_kyc)
    root_risk = str(root_kyc.get("risk_category", "")).lower()
    cp_all_low_reg = bool(counterparties) and all(
        is_registered(k) and str(k.get("risk_category", "")).lower() == "low" for k in counterparties
    )

    if multi_hop:
        low_risk_settlement = root_reg and root_risk == "low" and cp_all_low_reg and not any(
            p.is_suspicious for p in multi_hop
        )
        # Same registration corroboration as the rule engine (established registry, turnover covering the flows).
        corroborated = corr.corroborated_benign and not missing.has_explicit_missing_data
        if not degraded and not any_pep and (low_risk_settlement or corroborated):
            return (
                DispositionDecision.CLOSE_BENIGN,
                Decimal("0.76"),
                f"C0 Fair Baseline: {len(multi_hop)} path(s) in {window} scan corroborated by active registrations.",
            )
        return (
            DispositionDecision.ESCALATE_STR,
            ctx.policy.scoring.c0_escalate_confidence,
            f"C0 Fair Baseline: {len(multi_hop)} multi-hop path(s) detected in fixed {window} scan.",
        )

    corroborated = root_reg or corr.corroboration_score > 0
    if not degraded and state.kyc_profiles and corroborated and root_risk in ("low", "medium"):
        return (
            DispositionDecision.CLOSE_BENIGN,
            Decimal("0.78"),
            f"C0 Fair Baseline: 0 multi-hop paths in fixed {window} scan and commercial registration corroborated.",
        )
    return (
        DispositionDecision.REQUEST_INFO,
        ctx.policy.scoring.c0_request_info_confidence,
        f"C0 Fair Baseline: 0 multi-hop paths in fixed {window} scan without verified commercial registration.",
    )


def _c0_telemetry(
    params: GraphParams,
    scan_ms: float,
    draft_ms: float,
    ctx: RunContext,
    rationale: str,
    verification_failed: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tool_errors = len(ctx.box("primary").tool_errors)
    steps = [
        {"step": 1, "name": "Alert Intake & Validation", "status": "completed"},
        {"step": 2, "name": "Fixed Sequence Setup (No Agent Plan)", "status": "completed"},
        {
            "step": 3,
            "name": f"Fixed Graph, KYC & Registry Scan ({params.time_window_days}d / {params.max_hops}-hop)",
            "status": step_status(degraded=bool(tool_errors)),
            "duration_ms": round(scan_ms, 1),
        },
        {"step": 4, "name": "Fixed 3-Way Rule Synthesis", "status": "completed"},
        {
            "step": 5,
            "name": "Verification (Deterministic)",
            "status": step_status(failed=verification_failed),
            "duration_ms": round(draft_ms, 1),
        },
        {"step": 6, "name": "Human Approval", "status": "waiting_approval"},
        {"step": 7, "name": "Case Commit & Reporting", "status": "pending"},
    ]
    runs = [
        {
            "agent_id": "c0_pipeline",
            "agent_name": "Fair Fixed Deterministic Baseline (C0)",
            "task": (
                f"Fixed {params.time_window_days}d/{params.max_hops}-hop scan + root/counterparty KYC & registry + "
                "3-way rule (no replanning, no LLM)"
            ),
            "status": agent_status(tool_errors),
            "started_at": ctx.node_started_at.get("gather_evidence", utc_now_iso()),
            "duration_ms": round(scan_ms + draft_ms, 1),
            "tool_calls": ctx.ledger.calls_used,
            "summary": rationale,
        }
    ]
    return steps, runs


def _c0_hypotheses(
    state: InvestigationState,
    disposition: DispositionDecision,
    confidence: Decimal,
    citations: list[str],
    ev_ids: list[str],
) -> list[Hypothesis]:
    one = Decimal("1")
    susp_conf = confidence if disposition == DispositionDecision.ESCALATE_STR else to_confidence(one - confidence)
    benign_conf = confidence if disposition == DispositionDecision.CLOSE_BENIGN else to_confidence(one - susp_conf)
    return [
        Hypothesis(
            label=HypothesisLabel.SUSPICIOUS,
            explanation="Fixed-window multi-hop scatter-gather topology assessment (no replanning).",
            confidence=to_confidence(susp_conf),
            regulatory_citations=citations,
            evidence_ids=ev_ids,
        ),
        Hypothesis(
            label=HypothesisLabel.BENIGN,
            explanation="Fixed KYC and commercial registry corroboration check across root and counterparties.",
            confidence=to_confidence(benign_conf),
            regulatory_citations=citations,
            evidence_ids=ev_ids,
        ),
    ]


async def draft_node(state: InvestigationState, ctx: RunContext) -> dict[str, Any]:
    t0 = time.perf_counter()
    box = ctx.box("primary")
    params = _c0_graph_params(ctx)
    degraded = sorted({*state.degraded_evidence, *security_notes(box), *tool_error_notes(ctx)})
    disposition, confidence, rationale = _c0_three_way_decision(state, ctx, params, degraded)
    # Cite only clauses whose category fits the disposition's typology; fall back to all retrieved clauses.
    allowed_cats = typology_registry.allowed_categories_for_claim(disposition.value)
    all_citations = [str(c["clause_id"]) for c in state.regulatory_clauses if c.get("clause_id")]
    citations = [
        str(c["clause_id"])
        for c in state.regulatory_clauses
        if c.get("clause_id") and (not allowed_cats or str(c.get("category", "")) in allowed_cats)
    ] or all_citations
    if degraded:
        rationale += " Degraded evidence: " + "; ".join(degraded)
    _, missing = assess_state_evidence(state, ctx.policy, degraded=degraded)
    missing_items = list(missing.missing_evidence_items)
    rationale += " " + missing_evidence_sentence(missing_items)

    summaries = kyc_summaries(state.kyc_profiles, limit=4)
    ev_ids = [
        eid
        for eid in [
            *(p.path_id for p in state.fund_flow_paths),
            *(str(k.get("evidence_id", "")) for k in state.kyc_profiles),
            *(str(t.get("tx_id", "")) for t in state.transactions[:2]),
        ]
        if eid and eid in state.evidence_registry
    ]
    refs = [*ev_ids[:2], *citations[:2]]
    if refs:
        rationale += f" [refs: {', '.join(refs)}]"
    hypotheses = _c0_hypotheses(state, disposition, confidence, citations, ev_ids)
    outcome = await draft_and_verify(
        box=box,
        ledger=ctx.ledger,
        alert=state.alert,
        agent_label="auditguard-c0-fixed",
        thread_id=state.thread_id,
        disposition=disposition,
        confidence=confidence,
        paths=state.fund_flow_paths,
        hypotheses=hypotheses,
        citations=citations,
        summaries=summaries,
        registry=state.evidence_registry,
        calc_log=state.calc_log,
        missing_evidence=missing_items,
        replan_count=0,
        base_rationale=rationale,
        degraded=degraded,
        use_strong_model=False,
        verify=ctx.deterministic_verifier,
        allow_llm=False,
    )
    draft_ms = (time.perf_counter() - t0) * 1000
    scan_ms = ctx.timings.get("scan_ms", 0.0)
    ws = outcome.worksheet
    flow_summary = compute_network_flow_summary(
        state.alert.root_account, state.transactions, state.fund_flow_paths, state.kyc_profiles
    )
    steps, runs = _c0_telemetry(params, scan_ms, draft_ms, ctx, rationale, outcome.verification_failed)
    return {
        "worksheet": ws,
        "active_hypotheses": ws.hypotheses,
        "degraded_evidence": degraded,
        "flow_summary": flow_summary,
        "error": "verification_failed" if outcome.verification_failed else None,
        "is_complete": True,
        "current_node": "interrupt_required",
        "current_step": state.current_step + 1,
        "workflow_steps": steps,
        "agent_runs": runs,
        **sync_budget(ctx),
    }


async def run_fixed_pipeline(
    alert: Alert,
    thread_id: Optional[str] = None,
    verify: bool = True,
    budget_overrides: Optional[dict[str, Any]] = None,
    resume: bool = False,
    on_node: Optional[Callable[[dict[str, Any]], None]] = None,
    on_event: Optional[Callable[[str, dict[str, Any]], None]] = None,
) -> InvestigationState:
    from src.agent.graph import run_graph

    return await run_graph(
        alert=alert,
        mode=ROLE,
        thread_id=thread_id or f"thr-{uuid.uuid4().hex[:12]}",
        resume=resume,
        on_node=on_node,
        deterministic_verifier=verify,
        allow_llm=False,
        llm_mode="offline",
        budget_overrides=budget_overrides,
        emit=on_event,
    )
