"""
OpenRouter / OpenAI-Compatible Live LLM Client with Runtime Toggle & Budget Enforcement.

Security & Compliance Guarantees:
  - Never logs or exposes full API keys (masked preview only).
  - Enforces the 6-slot prompt rules: zero mental INR math, strict citation grounding,
    `<untrusted_data>` isolation, and prohibited guilt-claim filtering via `apply_output_guardrails`.
  - Pre-reserves conservative max-token USD cost before each call and records actual `prompt_tokens` +
    `completion_tokens` against `PolicyConfig.budgets.max_cost_usd_per_case`.
  - Offloads synchronous DB flag lookups via `asyncio.to_thread`, caches `.env` once, and reuses an
    application-lifespan `httpx.AsyncClient` when active.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Optional, TypeVar

from dotenv import dotenv_values
import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from src.config import get_policy, settings
from src.core.canonical import dec_str
from src.core.policy import BudgetLedger
from src.db.database import get_db, init_db
from src.agent.prompts import prompt_text
from src.guardrails.guardrails import apply_output_guardrails, wrap_untrusted_data
from src.observability.case_metrics import record_guardrail, record_llm_output_error

SchemaT = TypeVar("SchemaT", bound=BaseModel)
FLAG_ENABLED, FLAG_MODEL, FLAG_STRONG_MODEL = "llm_enabled", "llm_model", "llm_strong_model"
_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
_DOTENV_CACHE: Optional[dict[str, str]] = None
_SHARED_HTTP_CLIENT: Optional[httpx.AsyncClient] = None

NARRATIVE_SYSTEM_PROMPT = prompt_text("narrative")  # config/prompts/narrative.yaml


class LlmCallMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    used_live_llm: bool
    model: str
    error: Optional[str] = None


async def open_shared_llm_client() -> None:
    global _SHARED_HTTP_CLIENT
    if _SHARED_HTTP_CLIENT is None or _SHARED_HTTP_CLIENT.is_closed:
        _SHARED_HTTP_CLIENT = httpx.AsyncClient(timeout=float(get_policy().timeouts.llm_call_seconds))


async def close_shared_llm_client() -> None:
    global _SHARED_HTTP_CLIENT
    if _SHARED_HTTP_CLIENT is not None:
        if not _SHARED_HTTP_CLIENT.is_closed:
            await _SHARED_HTTP_CLIENT.aclose()
        _SHARED_HTTP_CLIENT = None


@asynccontextmanager
async def _http_client() -> AsyncIterator[httpx.AsyncClient]:
    timeout_s = float(get_policy().timeouts.llm_call_seconds)
    if _SHARED_HTTP_CLIENT is not None and not _SHARED_HTTP_CLIENT.is_closed:
        yield _SHARED_HTTP_CLIENT
        return
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        yield client


def _flag(key: str) -> Optional[str]:
    """Runtime admin selections live in the DB (`system_flags`), consistent across workers; never in .env."""
    try:
        init_db()
        with get_db() as conn:
            row = conn.execute("SELECT flag_value FROM system_flags WHERE flag_key = ?", (key,)).fetchone()
        return str(row["flag_value"]) if row else None
    except (sqlite3.Error, RuntimeError):
        return None


def _set_flag(key: str, value: str) -> None:
    init_db()
    with get_db() as conn:
        conn.execute(
            "INSERT INTO system_flags (flag_key, flag_value) VALUES (?, ?) "
            "ON CONFLICT(flag_key) DO UPDATE SET flag_value = excluded.flag_value",
            (key, value),
        )


def _cached_dotenv() -> dict[str, str]:
    global _DOTENV_CACHE
    if _DOTENV_CACHE is None:
        if _ENV_PATH.exists():
            raw = dotenv_values(_ENV_PATH)
            _DOTENV_CACHE = {k: str(v) for k, v in raw.items() if v is not None}
        else:
            _DOTENV_CACHE = {}
    return _DOTENV_CACHE


def reset_dotenv_cache() -> None:
    global _DOTENV_CACHE
    _DOTENV_CACHE = None


def chat_template_kwargs() -> Optional[dict[str, Any]]:
    """
    `OPENAI_CHAT_TEMPLATE_KWARGS`: JSON object forwarded as `chat_template_kwargs` to OpenAI-compatible local servers
    (e.g. `{"enable_thinking": false}` for Qwen on oMLX/vLLM, where thinking breaks JSON mode). Unset means none. It
    only shapes the wire request; cassette keys are computed from the request envelope and do not include it.
    """
    raw = (os.getenv("OPENAI_CHAT_TEMPLATE_KWARGS") or _cached_dotenv().get("OPENAI_CHAT_TEMPLATE_KWARGS", "")).strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"OPENAI_CHAT_TEMPLATE_KWARGS must be a JSON object: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("OPENAI_CHAT_TEMPLATE_KWARGS must be a JSON object")
    return parsed


def _resolve_api_key() -> str:
    dotenv_map = _cached_dotenv()
    for candidate in (
        os.getenv("OPENROUTER_API_KEY", ""),
        dotenv_map.get("OPENROUTER_API_KEY", ""),
        os.getenv("OPENAI_API_KEY", ""),
        dotenv_map.get("OPENAI_API_KEY", ""),
        settings.resolved_llm_api_key,
    ):
        c = candidate.strip()
        if c and not c.endswith("placeholder"):
            return c
    return ""


def _mask_key(key: str) -> str:
    if not key:
        return "not_configured"
    if len(key) <= 12:
        return "***"
    return f"{key[:10]}...{key[-4:]}"


def is_live_llm_active() -> bool:
    """Return True when LLM is enabled via DB flag / env / settings and a non-placeholder API key exists."""
    if not _resolve_api_key():
        return False
    runtime_flag = _flag(FLAG_ENABLED)
    if runtime_flag is not None:
        return runtime_flag == "true"
    raw_flag = os.getenv("LLM_ENABLED")
    if raw_flag is None:
        raw_flag = _cached_dotenv().get("LLM_ENABLED")
    if raw_flag is not None:
        return raw_flag.strip().lower() in ("1", "true", "yes", "on")
    return bool(settings.llm_enabled)


def get_active_models() -> tuple[str, str]:
    policy = get_policy()
    fast_m = _flag(FLAG_MODEL) or policy.model_for("c1_investigator").model_id
    strong_m = _flag(FLAG_STRONG_MODEL) or policy.model_for("c2_supervisor").model_id
    return fast_m, strong_m


def get_model_for_role(role: str, *, strong: bool = False) -> str:
    policy = get_policy()
    if strong or role == "c2_supervisor":
        return _flag(FLAG_STRONG_MODEL) or policy.model_for("c2_supervisor").model_id
    if role == "c2_specialists":
        return _flag(FLAG_MODEL) or policy.model_for("c2_specialists").model_id
    return _flag(FLAG_MODEL) or policy.model_for(role).model_id


def _load_runtime_llm_context(role: str, strong: bool = False) -> tuple[bool, str, str]:
    return is_live_llm_active(), get_model_for_role(role, strong=strong), _resolve_api_key()


async def _runtime_llm_context(role: str, *, strong: bool = False) -> tuple[bool, str, str]:
    return await asyncio.to_thread(_load_runtime_llm_context, role, strong)


def set_runtime_llm_config(
    enabled: Optional[bool] = None,
    model: Optional[str] = None,
    strong_model: Optional[str] = None,
) -> dict[str, Any]:
    """Persist an admin LLM selection in the DB. Models must be in PolicyConfig.allowed_models."""
    policy = get_policy()
    for slug in (model, strong_model):
        if slug is not None and not policy.is_allowed_model(slug):
            raise ValueError(f"model {slug!r} is not in the allowed model list")
    if enabled is not None:
        _set_flag(FLAG_ENABLED, "true" if enabled else "false")
    if model:
        _set_flag(FLAG_MODEL, model)
    if strong_model:
        _set_flag(FLAG_STRONG_MODEL, strong_model)
    return get_llm_status()


def get_llm_status() -> dict[str, Any]:
    key = _resolve_api_key()
    fast_m, strong_m = get_active_models()
    active = is_live_llm_active()
    return {
        "llm_enabled": active,
        "mode": "live_openrouter" if active else "offline_deterministic",
        "key_configured": bool(key),
        "key_preview": _mask_key(key),
        "base_url": os.getenv("OPENAI_BASE_URL") or settings.openai_base_url,
        "c1_and_specialist_model": fast_m,
        "c2_supervisor_model": strong_m,
        "supported_models": list(get_policy().allowed_models),
    }


def _build_payload(chosen_model: str, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    spec = get_policy().model_for(role)
    payload: dict[str, Any] = {"model": chosen_model, "messages": messages, "max_tokens": spec.max_tokens}
    effort_override = os.getenv("OPENAI_REASONING_EFFORT") or spec.reasoning_effort
    if effort_override and "gpt-5" in chosen_model:
        payload["reasoning"] = dict(effort=effort_override)
    else:
        payload["temperature"] = float(spec.temperature)
    if (extra := chat_template_kwargs()) is not None:
        payload["chat_template_kwargs"] = extra
    return payload


def _estimate_call_ceiling_usd(chosen_model: str, role: str, messages: list[dict[str, str]]) -> Decimal:
    policy = get_policy()
    spec = policy.model_for(role)
    approx_prompt_tokens = max(1, sum(len(m.get("content", "")) for m in messages) // 4)
    return policy.estimate_cost_usd(chosen_model, approx_prompt_tokens, spec.max_tokens)


def _headers(key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": settings.public_base_url,
        "X-Title": "AuditGuard AML Workbench",
    }


def _extract_json_dict(raw_content: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content.strip(), flags=re.IGNORECASE | re.DOTALL).strip()
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    parsed = json.loads(match.group(0) if match else cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON is not an object")
    return parsed


async def _traced_post(
    base_url: str, key: str, payload: dict[str, Any], *, role: str, call_site: str
) -> dict[str, Any]:
    """POST one chat completion inside an `llm` trace span (audit area 10); raises like the bare request did."""
    from src.llm.replay import prompt_header
    from src.observability import tracing

    messages = list(payload.get("messages") or [])
    version, agent = prompt_header({"messages": messages})
    model = str(payload.get("model", ""))
    started = time.perf_counter()
    with tracing.llm_span(model=model, llm_mode="live", messages=messages, role=agent or role, prompt_version=version,
                          temperature=payload.get("temperature"), max_tokens=payload.get("max_tokens"),
                          call_site=call_site) as span:
        async with _http_client() as client:
            resp = await client.post(f"{base_url}/chat/completions", headers=_headers(key), json=payload)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
        usage = data.get("usage") or {}
        p_toks, c_toks = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        choice = (data.get("choices") or [{}])[0]
        tracing.record_llm_result(
            span, model=str(data.get("model", model)), prompt_tokens=p_toks, completion_tokens=c_toks,
            cost_usd=get_policy().estimate_cost_usd(model, p_toks, c_toks), latency_s=time.perf_counter() - started,
            finish_reason=str(choice.get("finish_reason") or "stop"),
            output={"text": (choice.get("message") or {}).get("content")},
        )
    return data


def _record_usage(data: dict[str, Any], chosen_model: str, ledger: BudgetLedger) -> tuple[int, Decimal]:
    usage = data.get("usage") or {}
    p_toks = int(usage.get("prompt_tokens", 0))
    c_toks = int(usage.get("completion_tokens", 0))
    total = int(usage.get("total_tokens", p_toks + c_toks))
    cost = get_policy().estimate_cost_usd(chosen_model, p_toks, c_toks)
    ledger.record_llm_usage(p_toks, c_toks, cost)
    return total, cost


async def ping_openrouter(model: Optional[str] = None) -> dict[str, Any]:
    """Lightweight connectivity & key check against OpenRouter `/chat/completions`."""
    _, fast_m, key = await _runtime_llm_context("c1_investigator")
    if not key:
        return {"ok": False, "error": "No OPENROUTER_API_KEY / OPENAI_API_KEY configured in .env"}
    chosen = model or fast_m
    base_url = (os.getenv("OPENAI_BASE_URL") or settings.openai_base_url).rstrip("/")
    payload = _build_payload(chosen, "c1_investigator", [{"role": "user", "content": "Reply with exact word: READY"}])
    try:
        data = await _traced_post(base_url, key, payload, role="c1_investigator", call_site="ping")
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        reply = str(msg.get("content") or "").strip()
        usage = data.get("usage") or {}
        return {
            "ok": True,
            "model": data.get("model", chosen),
            "reply": reply or "READY",
            "tokens": usage.get("total_tokens", 0),
        }
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return {"ok": False, "model": chosen, "error": str(exc)}


def _guard_optional(text: Any) -> Optional[str]:
    val = str(text or "").strip()
    if not val:
        return None
    guard = apply_output_guardrails(val)
    if not guard.allowed:
        record_guardrail("output", "blocked", str(guard.blocked_reason))
    return val if guard.allowed else None


def _narrative_evidence_dict(
    alert_id: str,
    disposition: str,
    confidence: Decimal,
    replan_count: int,
    kyc_summaries: list[str],
    citations: list[str],
    verifier_feedback: Optional[list[dict[str, Any]]],
    paths_summary: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "alert_id": alert_id,
        "recommended_disposition": disposition,
        "assessment_confidence": dec_str(confidence.quantize(Decimal("0.01"))),
        "replan_passes": replan_count,
        "kyc_and_commercial_registry": kyc_summaries[:4],
        "verified_citations": citations[:5],
        "previous_draft_failed_verification": verifier_feedback or [],
        "decimal_verified_paths": [
            {
                "path_id": p.get("path_id"),
                "hops": p.get("hop_count"),
                "outflow_inr": p.get("total_outflow_inr"),
                "consolidated_inr": p.get("total_consolidated_inr"),
                "retention_pct": p.get("retention_pct"),
                "span_days": p.get("time_span_days"),
            }
            for p in paths_summary[:3]
        ],
    }


def _offline_narrative(rationale: str, model: str = "offline-deterministic") -> dict[str, Any]:
    return {
        "used_live_llm": False,
        "model": model,
        "rationale": rationale,
        "suspicious_explanation": None,
        "benign_explanation": None,
        "tokens_used": 0,
        "cost_usd": Decimal("0"),
    }


async def synthesize_investigation_narrative(
    *,
    alert_id: str,
    disposition: str,
    confidence: Decimal,
    paths_summary: list[dict[str, Any]],
    kyc_summaries: list[str],
    citations: list[str],
    replan_count: int,
    fallback_rationale: str,
    use_strong_model: bool = False,
    role_override: Optional[str] = None,
    ledger: BudgetLedger,
    verifier_feedback: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Generate evidence-grounded rationale via OpenRouter when active & within budget; otherwise return fallback."""
    role = role_override or ("c2_supervisor" if use_strong_model else "c1_investigator")
    active, chosen, key = await _runtime_llm_context(role, strong=use_strong_model and role_override is None)
    if not active:
        return _offline_narrative(fallback_rationale)
    evidence = _narrative_evidence_dict(
        alert_id, disposition, confidence, replan_count, kyc_summaries, citations, verifier_feedback, paths_summary
    )
    messages = [
        {"role": "system", "content": NARRATIVE_SYSTEM_PROMPT},
        {
            # The evidence is structured and already screened, but it quotes tool output (KYC text, path IDs), so it
            # travels in the same untrusted envelope as every other tool result (audit AG2-22).
            "role": "user",
            "content": "Verified investigation evidence:\n"
            + wrap_untrusted_data(json.dumps(evidence, indent=2, default=str), "investigation_evidence"),
        },
    ]
    if not ledger.check_llm_allowed(_estimate_call_ceiling_usd(chosen, role, messages)).allowed:
        return _offline_narrative(fallback_rationale)
    base_url = (os.getenv("OPENAI_BASE_URL") or settings.openai_base_url).rstrip("/")
    payload = _build_payload(chosen, role, messages)
    try:
        data = await _traced_post(base_url, key, payload, role=role, call_site="generate_narrative")
        total_toks, est_cost = _record_usage(data, chosen, ledger)
        raw_content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        parsed = _extract_json_dict(raw_content)
        cand = str(parsed.get("rationale") or "").strip()
        guard = apply_output_guardrails(cand)
        if not guard.allowed:
            record_guardrail("output", "blocked", str(guard.blocked_reason))
        rationale = f"[Live LLM: {chosen}] {guard.scrubbed_text}" if (cand and guard.allowed) else fallback_rationale
        return {
            "used_live_llm": True,
            "model": data.get("model", chosen),
            "rationale": rationale,
            "suspicious_explanation": _guard_optional(parsed.get("suspicious_explanation")),
            "benign_explanation": _guard_optional(parsed.get("benign_explanation")),
            "tokens_used": total_toks,
            "cost_usd": est_cost,
        }
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return _offline_narrative(fallback_rationale, model="offline-fallback")


async def chat_json(
    *,
    system: str,
    user: str,
    schema: type[SchemaT],
    ledger: BudgetLedger,
    role: str = "c1_investigator",
    strong: bool = False,
) -> tuple[Optional[SchemaT], LlmCallMeta]:
    """Budget-checked structured LLM call returning `(validated_model, meta)` or `(None, meta)` on failure."""
    active, chosen, key = await _runtime_llm_context(role, strong=strong)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if not active:
        return None, LlmCallMeta(used_live_llm=False, model="offline")
    ceiling_usd = _estimate_call_ceiling_usd(chosen, role, messages)
    if not ledger.check_llm_allowed(ceiling_usd).allowed:
        return None, LlmCallMeta(used_live_llm=False, model="budget_exhausted", error="BUDGET_EXCEEDED")
    base_url = (os.getenv("OPENAI_BASE_URL") or settings.openai_base_url).rstrip("/")
    payload = _build_payload(chosen, role, messages)
    try:
        data = await _traced_post(base_url, key, payload, role=role, call_site="chat_json")
        _record_usage(data, chosen, ledger)
        raw = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        return schema.model_validate(_extract_json_dict(raw)), LlmCallMeta(used_live_llm=True, model=chosen)
    except (httpx.HTTPError, ValueError, ValidationError, KeyError) as exc:
        if not isinstance(exc, httpx.HTTPError):  # transport errors are counted by the LLM span
            record_llm_output_error("schema_failure" if isinstance(exc, ValidationError) else "invalid_json")
        return None, LlmCallMeta(used_live_llm=True, model=chosen, error=f"{type(exc).__name__}: {exc}"[:240])
