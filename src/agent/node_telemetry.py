"""Workflow-step and agent-run telemetry for the deterministic rule-engine and C2 graphs (`nodes.draft_worksheet_node`).

Statuses come from real outcomes (tool errors, verification result) and start times from the graph's node clock
(audit AG2-08), not from fixed values.
"""

from __future__ import annotations

from typing import Any

from src.agent.planning import RunContext, all_tool_errors
from src.agent.telemetry import agent_status, step_status
from src.db.database import utc_now_iso
from src.models import InvestigationState

__all__ = ["graph_telemetry"]


def _c2_runs(
    state: InvestigationState, ctx: RunContext, now: str, flow_ms: float, ev_ms: float, critic_ms: float, summary: str
) -> list[dict[str, Any]]:
    tw, mh = (state.plan.graph_params.time_window_days, state.plan.graph_params.max_hops) if state.plan else (0, 0)
    multi = sum(1 for p in state.fund_flow_paths if p.hop_count >= 2)
    specs = (
        ("flow_tracer", "Flow Tracing Agent", f"Graph ({tw}d, {mh} hops) & Decimal conservation", flow_ms,
         f"Found {len(state.fund_flow_paths)} candidate paths ({multi} multi-hop)", "flow_tracer"),
        ("benign_investigator", "Benign Context Agent", "Multi-bank KYC & GST/MCA/80G/Chit registry checks", ev_ms,
         f"Verified {len(state.kyc_profiles)} KYC/registry record(s)", "parallel_specialists"),
        ("regulatory_analyst", "Regulatory Research Agent", "Hybrid RAG over Indian AML corpus", ev_ms,
         f"Retrieved {len(state.regulatory_clauses)} regulatory clauses", "parallel_specialists"),
        ("reporter_critic", "Reporting & Critique Agent", "Verifier v2 & SHA-256 worksheet draft",
         round(critic_ms, 1), summary, "reporter_critic"),
    )
    return [
        {
            "agent_id": aid,
            "agent_name": name,
            "task": task,
            "status": agent_status(len(ctx.box(aid).tool_errors)),
            "started_at": ctx.node_started_at.get(node, now),
            "duration_ms": dur,
            "tool_calls": ctx.box(aid).calls,
            "summary": summ,
        }
        for aid, name, task, dur, summ, node in specs
    ]


def graph_telemetry(
    state: InvestigationState, ctx: RunContext, worksheet_summary: str, critic_ms: float, verification_failed: bool
) -> dict[str, Any]:
    flow_ms, ev_ms = round(ctx.timings.get("flow_ms", 0.0), 1), round(ctx.timings.get("evidence_ms", 0.0), 1)
    tool_errors = all_tool_errors(ctx)
    steps = [
        {"step": 1, "name": "Alert Intake & Validation", "status": "completed"},
        {"step": 2, "name": "Investigation Planning", "status": "completed"},
        {
            "step": 3,
            "name": ("Parallel Investigation" if ctx.parallel else "ReAct Evidence Gathering")
            + (f" ({state.replan_count} Replan)" if state.replan_count and not ctx.parallel else ""),
            "status": step_status(degraded=bool(tool_errors)),
            "duration_ms": round(flow_ms + ev_ms, 1),
        },
        {"step": 4, "name": "Evidence Synthesis", "status": "completed"},
        {
            "step": 5,
            "name": "Verification (Deterministic)",
            "status": step_status(failed=verification_failed),
            "duration_ms": round(critic_ms, 1),
        },
        {"step": 6, "name": "Human Approval", "status": "waiting_approval"},
        {"step": 7, "name": "Case Commit & Reporting", "status": "pending"},
    ]
    now = utc_now_iso()
    if ctx.parallel:
        runs = _c2_runs(state, ctx, now, flow_ms, ev_ms, critic_ms, worksheet_summary)
    else:
        runs = [
            {
                "agent_id": "c1_investigator",
                "agent_name": "C1 Single-Agent ReAct Investigator",
                "task": "Unified graph traversal, KYC/registry verification, RAG lookup & bounded replanning",
                "status": agent_status(len(tool_errors)),
                "started_at": ctx.node_started_at.get("plan", now),
                "duration_ms": round(flow_ms + ev_ms + critic_ms, 1),
                "tool_calls": ctx.ledger.calls_used,
                "summary": worksheet_summary,
            }
        ]
    return {"workflow_steps": steps, "agent_runs": runs}
