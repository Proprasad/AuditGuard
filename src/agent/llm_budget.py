"""
Budget-gated LLM calls for the C1/C2 loops (audit AG2-10).

Every `llm_client.chat` goes through `budgeted_chat`: the call's worst-case cost (prompt ~ chars/4 plus `max_tokens`
of completion, priced from `config/models.yaml`) is reserved in the run's `BudgetLedger` before the request is sent,
and replaced by the actual cost when the response arrives. A call that could push the case past
`budgets.max_cost_usd_per_case` is never sent.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from src.agent.planning import RunContext
from src.llm.client import LLMClientProtocol
from src.llm.cost import estimate_prompt_ceiling_usd
from src.llm.schemas import ChatResponse
from src.observability import tracing


async def budgeted_chat(
    ctx: RunContext,
    llm_client: LLMClientProtocol,
    messages: list[dict[str, Any]],
    *,
    model: str,
    temperature: Decimal,
    max_tokens: int,
    tools: Optional[list[dict[str, Any]]] = None,
    role: str = "",
) -> Optional[ChatResponse]:
    """Send one chat turn if the reserved worst-case cost fits the budget; `None` means the budget refused it."""
    ceiling = estimate_prompt_ceiling_usd(model, messages, max_tokens)
    if not ctx.ledger.try_reserve_llm(ceiling).allowed:
        return None
    try:
        with tracing.agent_role(role):  # names the agent on the trace's `llm` span (audit area 10)
            resp = await llm_client.chat(
                messages,
                tools=tools,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                seed=ctx.seed,
            )
    finally:
        ctx.ledger.release_llm_reservation(ceiling)
    ctx.ledger.record_llm_usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.cost_usd)
    return resp
