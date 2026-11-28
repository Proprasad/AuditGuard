"""
C2 building blocks used by the LangGraph stage nodes in `src/agent/c2_stages.py` (`src/agent/c2_loop.py`).

  * `_supervisor_plan`: supervisor LLM emits typed `SpecialistHandOff`s with slices of the shared `BudgetLedger`.
  * `_run_evidence_specialist`: one RBAC-scoped specialist LLM tool loop (flow_tracer, benign_investigator,
    regulatory_analyst; the latter two run in parallel).
  * `_supervisor_should_replan`: supervisor replan check, bounded by `budgets.max_replans` on the supervisor-side
    `replan_attempts` counter in `c2_stages` (audit AG-12).
  * `_run_reporter_critic`: drafts via `finish(...)`, runs `verify_worksheet`, and may run ONE correction round
    before the fail-closed fallback.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
import json
import re
from typing import Any, Optional

from pydantic import Field, ValidationError

from src.agent.loop import execute_tool_turn_batch, persist_forced_finish
from src.agent.loop_context import tool_message
from src.agent.planning import RunContext, emit_tool_event, resolve_model_for_role
from src.agent.prompts import render_c2_supervisor_prompt, render_specialist_prompt
from src.agent.tooling import is_error
from src.agent.tools import AgentToolRuntime, build_openai_tools
from src.core.canonical import Ratio
from src.memory.store import memory_store, trim_live_context
from src.memory.subject_history import render_subject_history, subject_history
from src.reflexion.retrieval import observed_feature_text, select_lessons
from src.llm.client import LLMClientProtocol
from src.models import (
    DispositionWorksheet,
    InvestigationState,
    SpecialistFinding,
    SpecialistHandOff,
    StrictModel,
)

CRITIC_MAX_TURNS = 4


class SupervisorPlanOutput(StrictModel):
    steps: list[str] = Field(min_length=1)
    handoffs: list[SpecialistHandOff] = Field(min_length=1)
    selected_specialists: list[str] = Field(default_factory=list)
    execution_order: list[Any] = Field(default_factory=list)
    selection_rationale: dict[str, str] = Field(default_factory=dict)
    dependencies: dict[str, list[str]] = Field(default_factory=dict)
    completion_conditions: list[str] = Field(default_factory=list)
    replan_conditions: list[str] = Field(default_factory=list)


def _finding_for_prompt(f: SpecialistFinding) -> dict[str, Any]:
    # Identical in live, record and replay, so a recorded cassette replays exactly. Run telemetry (wall-clock
    # `duration_ms`) is not evidence and would make every request unique, so it never enters a prompt.
    return f.model_dump(mode="json", exclude={"execution_metadata"})


class SupervisorReplanCheck(StrictModel):
    request_replan: bool = False
    time_window_days: int = 18
    max_hops: int = 4
    amount_tolerance: Ratio = Decimal("0.1500")
    reason: str = ""


def _parse_json_obj(raw: str) -> Optional[dict[str, Any]]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL).strip()
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


async def _supervisor_plan(
    state: InvestigationState,
    ctx: RunContext,
    llm_client: LLMClientProtocol,
    lessons: list[str],
) -> tuple[list[str], dict[str, SpecialistHandOff], Any]:
    from src.agent.c2_routing import build_routing_plan

    max_calls = ctx.policy.budgets.max_tool_calls
    fallback_routing, fallback_handoffs = build_routing_plan(None, [], max_calls)
    fallback_steps = [f"[{h.target_agent}] {h.objective}" for h in fallback_handoffs.values()]
    if not ctx.ledger.check_llm_allowed().allowed:
        return fallback_steps, fallback_handoffs, fallback_routing

    spec = ctx.policy.model_for("c2_supervisor")
    model_id = await asyncio.to_thread(resolve_model_for_role, ctx, "c2_supervisor", strong=True)
    history = await asyncio.to_thread(subject_history, state.alert, memory_enabled=ctx.memory_enabled)
    user_prompt = (
        f"Plan investigation for Alert `{state.alert.alert_id}` (root=`{state.alert.root_account}`, "
        f"amount=`INR {state.alert.total_amount_inr}`, rule=`{state.alert.rule_name}`)."
        f"{render_subject_history(history)}\n"
        "Return JSON: "
        '{"steps": ["..."], "handoffs": ['
        '{"task_id":"HO-FLOW","target_agent":"flow_tracer","objective":"...","allowed_tool_budget":4},'
        '{"task_id":"HO-BENIGN","target_agent":"benign_investigator","objective":"...","allowed_tool_budget":5},'
        '{"task_id":"HO-REG","target_agent":"regulatory_analyst","objective":"...","allowed_tool_budget":2},'
        '{"task_id":"HO-CRITIC","target_agent":"reporter_critic","objective":"...","allowed_tool_budget":2}]}'
    )
    resp = await llm_client.chat(
        [
            {"role": "system", "content": render_c2_supervisor_prompt(ctx.policy, lessons)},
            {"role": "user", "content": user_prompt},
        ],
        model=model_id,
        temperature=spec.temperature,
        max_tokens=spec.max_tokens,
        seed=ctx.seed,
    )
    ctx.ledger.record_llm_usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.cost_usd)
    parsed_dict = _parse_json_obj(resp.text)
    if parsed_dict is not None:
        try:
            validated = SupervisorPlanOutput.model_validate(parsed_dict)
            routing, enriched_ho = build_routing_plan(
                parsed_dict, validated.handoffs, max_calls
            )
            return validated.steps, enriched_ho, routing
        except ValidationError:
            pass
    return fallback_steps, fallback_handoffs, fallback_routing


async def _run_evidence_specialist(
    *,
    handoff: SpecialistHandOff,
    runtime: AgentToolRuntime,
    ctx: RunContext,
    llm_client: LLMClientProtocol,
    context_summary: dict[str, Any],
    replanning_enabled: bool = False,
    max_turns: Optional[int] = None,
) -> SpecialistFinding:
    role = handoff.target_agent
    runtime.box.set_sub_budget(runtime.box.calls + handoff.allowed_tool_budget)
    calls_before = runtime.box.calls
    keys_before = set(runtime.evidence_registry.keys())
    spec = ctx.policy.model_for("c2_specialists")
    model_id = await asyncio.to_thread(resolve_model_for_role, ctx, "c2_specialists")
    tools = build_openai_tools(role, include_finish=False, replanning_enabled=replanning_enabled)
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": render_specialist_prompt(role, handoff.objective, handoff.allowed_tool_budget, context_summary),
        },
        {"role": "user", "content": f"Execute hand-off `{handoff.task_id}` now using your allowed tools."},
    ]
    window = ctx.policy.memory.live_context_window_messages
    summary_text = ""
    for _ in range(max_turns if max_turns is not None else ctx.policy.agent_limits.c2_specialist_max_turns):
        if not ctx.ledger.check_llm_allowed().allowed:
            break
        resp = await llm_client.chat(
            trim_live_context(messages, window),
            tools=tools,
            model=model_id,
            temperature=spec.temperature,
            max_tokens=spec.max_tokens,
            seed=ctx.seed,
        )
        ctx.ledger.record_llm_usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.cost_usd)
        messages.append(resp.to_assistant_message())
        if resp.text.strip():
            summary_text = resp.text.strip()
        if not resp.tool_calls:
            break
        stop_specialist = False
        for tc in resp.tool_calls:
            res = await runtime.execute(tc.name, tc.arguments)
            await emit_tool_event(ctx, runtime.role, tc.name, res, len(runtime.tool_execution_log))
            messages.append(tool_message(tc, res, defenses_enabled=runtime.box.defenses_enabled))
            if is_error(res) and res.get("error_code") in ("BUDGET_EXCEEDED", "SPECIALIST_BUDGET_EXCEEDED"):
                stop_specialist = True
        if stop_specialist:
            break

    added = sorted(set(runtime.evidence_registry.keys()) - keys_before)
    multi = sum(1 for p in runtime.fund_flow_paths if p.hop_count >= 2)
    rec_replan = {"expand_window": True} if (role == "flow_tracer" and not multi and runtime.transactions) else None
    return SpecialistFinding(
        task_id=handoff.task_id,
        agent_name=role,
        summary=(summary_text or f"{role} completed ({len(added)} evidence item(s) added)")[:300],
        tool_calls=runtime.box.calls - calls_before,
        evidence_ids_added=added,
        recommended_replan=rec_replan,
    )


async def _supervisor_should_replan(
    ctx: RunContext,
    llm_client: LLMClientProtocol,
    findings: list[SpecialistFinding],
    flow_rt: AgentToolRuntime,
) -> Optional[SupervisorReplanCheck]:
    if not (
        ctx.replanning_enabled
        and ctx.policy.budgets.max_replans >= 1
        and flow_rt.transactions
        and ctx.ledger.calls_used + 2 <= ctx.policy.budgets.max_tool_calls
        and ctx.ledger.check_llm_allowed().allowed
    ):
        return None
    spec = ctx.policy.model_for("c2_supervisor")
    model_id = await asyncio.to_thread(resolve_model_for_role, ctx, "c2_supervisor", strong=True)
    gb = ctx.policy.graph_bounds
    prompt_findings = [_finding_for_prompt(f) for f in findings]
    lessons: list[str] = []
    if ctx.reflexion_enabled and ctx.memory_enabled:
        observed = observed_feature_text(flow_rt.alert, flow_rt.fund_flow_paths, flow_rt.transactions)
        lessons = await asyncio.to_thread(select_lessons, memory_store, observed, ctx.policy)
        ctx.offered_lessons.extend(les for les in lessons if les not in ctx.offered_lessons)
    lesson_txt = "".join(f"Reviewed playbook lesson matching the observed flows: {les}\n" for les in lessons)
    prompt = (
        f"Specialist findings:\n{json.dumps(prompt_findings, indent=2)}\n"
        f"{lesson_txt}"
        f"Paths reconstructed so far: {len(flow_rt.fund_flow_paths)} "
        f"(multi-hop={sum(1 for p in flow_rt.fund_flow_paths if p.hop_count >= 2)}).\n"
        f"Bounds: time_window_days=[{gb.time_window_days.min}..{gb.time_window_days.max}], "
        f"max_hops=[{gb.max_hops.min}..{gb.max_hops.max}], "
        f"amount_tolerance=[{gb.amount_tolerance.min}..{gb.amount_tolerance.max}].\n"
        'Return JSON: {"request_replan": true|false, "time_window_days": 18, '
        '"max_hops": 4, "amount_tolerance": "0.15", "reason": "..."}'
    )
    resp = await llm_client.chat(
        [
            {"role": "system", "content": render_c2_supervisor_prompt(ctx.policy)},
            {"role": "user", "content": prompt},
        ],
        model=model_id,
        temperature=spec.temperature,
        max_tokens=512,
        seed=ctx.seed,
    )
    ctx.ledger.record_llm_usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.cost_usd)
    raw = _parse_json_obj(resp.text)
    if raw is not None:
        try:
            verdict = SupervisorReplanCheck.model_validate(raw)
            return verdict if verdict.request_replan else None
        except ValidationError:
            return None
    return None


def _critic_initial_messages(
    handoff: SpecialistHandOff,
    merged_rt: AgentToolRuntime,
    state: InvestigationState,
    findings: list[SpecialistFinding],
) -> list[dict[str, Any]]:
    ev_preview: dict[str, Any] = {
        "alert_id": state.alert.alert_id,
        "alert_amount_inr": str(state.alert.total_amount_inr),
        "specialist_findings": [_finding_for_prompt(f) for f in findings],
        "candidate_paths": [p.model_dump(mode="json") for p in merged_rt.fund_flow_paths[:3]],
        "kyc_profiles": merged_rt.kyc_profiles[:5],
        "regulatory_clauses": [
            {"clause_id": c["clause_id"], "title": c.get("title", "")} for c in merged_rt.regulatory_clauses[:5]
        ],
        "known_evidence_ids": sorted(merged_rt.evidence_registry.keys())[:60],
    }
    if state.hypothesis_assessment:
        ev_preview["hypothesis_assessment"] = state.hypothesis_assessment
    if state.critic_assessment:
        ev_preview["preliminary_critique"] = state.critic_assessment
    if merged_rt.replan_records:
        ev_preview["replan_records"] = merged_rt.replan_records[-2:]
    sys_prompt = render_specialist_prompt(
        "reporter_critic", handoff.objective, handoff.allowed_tool_budget, ev_preview
    )
    return [
        {"role": "system", "content": sys_prompt},
        {
            "role": "user",
            "content": (
                "Synthesize the specialist findings, use `calc` if any figure is needed, and invoke `finish` "
                "with both `suspicious_hypothesis` and `benign_hypothesis`, exact `evidence_ids` from "
                "`known_evidence_ids`, `regulatory_citations`, and a non-empty `missing_evidence` list."
            ),
        },
    ]


async def _run_reporter_critic(
    *,
    handoff: SpecialistHandOff,
    merged_rt: AgentToolRuntime,
    state: InvestigationState,
    ctx: RunContext,
    llm_client: LLMClientProtocol,
    findings: list[SpecialistFinding],
) -> tuple[DispositionWorksheet, SpecialistFinding]:
    merged_rt.box.set_sub_budget(merged_rt.box.calls + max(2, handoff.allowed_tool_budget))
    calls_before = merged_rt.box.calls
    spec = ctx.policy.model_for("c2_specialists")
    model_id = await asyncio.to_thread(resolve_model_for_role, ctx, "c2_specialists")
    tools = build_openai_tools("reporter_critic", include_finish=True, replanning_enabled=False)
    messages = _critic_initial_messages(handoff, merged_rt, state, findings)

    repair_used = False
    forced_reason = "reporter_critic finished turns without valid finish"
    last_model = model_id
    worksheet: Optional[DispositionWorksheet] = None

    for turn in range(CRITIC_MAX_TURNS):
        if not ctx.ledger.check_llm_allowed().allowed:
            forced_reason = "cost budget exhausted before reporter_critic finish"
            break
        resp = await llm_client.chat(
            messages,
            tools=tools,
            model=model_id,
            temperature=spec.temperature,
            max_tokens=spec.max_tokens,
            seed=ctx.seed,
        )
        last_model = resp.model or model_id
        ctx.ledger.record_llm_usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.cost_usd)
        messages.append(resp.to_assistant_message())
        if not resp.tool_calls:
            if turn + 1 < CRITIC_MAX_TURNS:
                messages.append({"role": "user", "content": "Call the `finish` tool now to submit the worksheet."})
                continue
            break
        ws, repair_used, abort, batch_reason = await execute_tool_turn_batch(
            tool_calls=resp.tool_calls,
            messages=messages,
            runtime=merged_rt,
            ctx=ctx,
            state=state,
            model_name=last_model,
            repair_used=repair_used,
            turns_left=(turn + 1 < CRITIC_MAX_TURNS),
        )
        if batch_reason:
            forced_reason = batch_reason
        if ws is not None:
            worksheet = ws
            break
        if abort:
            break

    if worksheet is None:
        worksheet = await persist_forced_finish(
            runtime=merged_rt,
            ctx=ctx,
            alert=state.alert,
            thread_id=state.thread_id,
            model_name=last_model,
            reason=forced_reason,
        )
    finding = SpecialistFinding(
        task_id=handoff.task_id,
        agent_name="reporter_critic",
        summary=f"Drafted {worksheet.worksheet_id} ({worksheet.recommended_disposition.value})",
        tool_calls=merged_rt.box.calls - calls_before,
        evidence_ids_added=[worksheet.worksheet_id],
    )
    return worksheet, finding


