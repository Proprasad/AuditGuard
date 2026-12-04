"""
PolicyConfig (validated, fail-fast) and the per-run BudgetLedger.

`config/models.yaml` is the single source of truth for budgets, policy bounds, model slugs, temperatures,
suspicion rules and structuring thresholds. Selected environment variables override individual values
(see `ENV_OVERRIDES`). Pure module: callers pass the environment mapping explicitly.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from src.core.canonical import to_decimal, to_money, to_ratio, to_usd


class PolicyConfigError(ValueError):
    """Raised at startup when config/models.yaml (+ env overrides) is missing or invalid."""


def _lenient_decimal(value: Any) -> Decimal:
    """Config files are trusted human input: allow float literals, converting through str exactly."""
    if isinstance(value, float):
        value = str(value)
    return to_decimal(value, Decimal("0.000001"))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelSpec(_Strict):
    provider: str
    model_id: str
    temperature: Decimal
    max_tokens: int = Field(gt=0)
    reasoning_effort: str | None = None
    # How JSON output is requested where a caller asks for it (the judge): `json_schema` sends the output model's
    # schema so the server constrains decoding (small local models nest fields wrongly under plain JSON mode).
    response_format: Literal["json_object", "json_schema"] = "json_object"

    @field_validator("temperature", mode="before")
    @classmethod
    def _temp(cls, v: Any) -> Decimal:
        return _lenient_decimal(v)


class Price(_Strict):
    input_per_million_usd: Decimal
    output_per_million_usd: Decimal

    @field_validator("input_per_million_usd", "output_per_million_usd", mode="before")
    @classmethod
    def _p(cls, v: Any) -> Decimal:
        return _lenient_decimal(v)


MAX_REPLANS_CEILING = 10


class Budgets(_Strict):
    max_tool_calls: int = Field(gt=0)
    # Bounded so the replan loop and its derived LangGraph recursion limit stay small (audit AG2-20).
    max_replans: int = Field(ge=0, le=MAX_REPLANS_CEILING)
    max_critique_retries: int = Field(ge=0)
    max_cost_usd_per_case: Decimal

    @field_validator("max_cost_usd_per_case", mode="before")
    @classmethod
    def _c(cls, v: Any) -> Decimal:
        return to_usd(_lenient_decimal(v))


class Timeouts(_Strict):
    mcp_call_seconds: int = Field(gt=0)
    llm_call_seconds: int = Field(gt=0)
    sse_stream_seconds: int = Field(default=600, gt=0)
    sse_poll_interval_seconds: Decimal = Decimal("0.4")

    @field_validator("sse_poll_interval_seconds", mode="before")
    @classmethod
    def _poll(cls, v: Any) -> Decimal:
        return _lenient_decimal(v)


class IntRange(_Strict):
    min: int
    max: int
    default: int

    @model_validator(mode="after")
    def _ordered(self) -> IntRange:
        if not self.min <= self.default <= self.max:
            raise ValueError(f"range must satisfy min<=default<=max, got {self.min}/{self.default}/{self.max}")
        return self


class DecRange(_Strict):
    min: Decimal
    max: Decimal
    default: Decimal

    @field_validator("min", "max", "default", mode="before")
    @classmethod
    def _d(cls, v: Any) -> Decimal:
        return to_ratio(_lenient_decimal(v))

    @model_validator(mode="after")
    def _ordered(self) -> DecRange:
        if not self.min <= self.default <= self.max:
            raise ValueError("range must satisfy min<=default<=max")
        return self


class GraphBounds(_Strict):
    time_window_days: IntRange
    max_hops: IntRange
    amount_tolerance: DecRange
    min_intermediaries: IntRange


class GraphLimits(_Strict):
    max_raw_paths: int = Field(gt=0)
    max_paths_returned: int = Field(gt=0)
    anchor_lookback_days: int = Field(ge=0)


class SuspicionRules(_Strict):
    scatter_gather_min_nodes: int
    rapid_layering_max_days: int
    rapid_layering_min_nodes: int
    fee_skim_min_ratio: Decimal

    @field_validator("fee_skim_min_ratio", mode="before")
    @classmethod
    def _r(cls, v: Any) -> Decimal:
        return to_ratio(_lenient_decimal(v))


class Structuring(_Strict):
    threshold_inr: Decimal
    floor_inr: Decimal

    @field_validator("threshold_inr", "floor_inr", mode="before")
    @classmethod
    def _m(cls, v: Any) -> Decimal:
        return to_money(_lenient_decimal(v))


class MemoryPolicy(_Strict):
    short_term_window_messages: int = Field(gt=0)
    live_context_window_messages: int = Field(gt=0)
    subject_history_max_episodes: int = Field(gt=0)


class LessonRetrieval(_Strict):
    top_k: int = Field(gt=0)
    min_overlap: int = Field(gt=0)


class DenseBlend(_Strict):
    svd: Decimal
    subword: Decimal


class RerankWeights(_Strict):
    rrf: Decimal
    bm25: Decimal
    dense: Decimal
    coverage: Decimal
    bigram: Decimal
    title: Decimal
    id_hit: Decimal


class AbstentionThresholds(_Strict):
    bm25_min: Decimal
    bm25_soft_min: Decimal
    bm25_per_token: Decimal
    dense_min: Decimal
    coverage_min: Decimal
    term_hit_min: int = Field(ge=1)
    short_query_bm25_min: Decimal
    short_query_dense_min: Decimal
    low_term_dense_min: Decimal


class DecompositionPolicy(_Strict):
    """Compound-query decomposition in `search_regulations` (full query + sub-queries merged by weighted RRF)."""

    separators: tuple[str, ...] = (";",)
    min_part_chars: int = Field(default=8, ge=1)
    max_parts: int = Field(default=3, ge=2)
    full_query_weight: Decimal = Decimal("1.4")
    sub_query_weight: Decimal = Decimal("0.8")
    full_query_top_k: int = Field(default=8, ge=1)
    sub_query_top_k: int = Field(default=6, ge=1)


class RetrievalPolicy(_Strict):
    backend: Literal["builtin", "neural"] = "builtin"
    embedding_model: str
    reranker_model: str
    embedding_query_prefix: str = ""
    expansion_table_sha256: str
    rrf_k: int
    top_k_dense: int
    top_k_bm25: int
    top_k_final: int
    bm25_k1: Decimal
    bm25_b: Decimal
    dense_blend: DenseBlend
    rerank_weights: RerankWeights
    abstention: AbstentionThresholds
    # Experiment knobs (RAG review Wave 1); every default reproduces the pipeline measured before they existed.
    # `dense_encoder` / `reranker` pick the dense arm and the final ranking independently of `backend`
    # (`backend: neural` still means `embedding_model` + `reranker_model`).
    dense_encoder: str = "builtin"  # "builtin" (SVD/LSA) or a sentence-transformers model id
    embedding_doc_prefix: str = ""  # passage-side prefix for asymmetric encoders (e5: "passage: ")
    reranker: str = "weighted"  # "weighted" (feature sum), "none" (RRF order) or a cross-encoder model id
    rerank_shortlist: int = Field(default=15, ge=1)  # RRF candidates passed to the final ranking
    abstention_signal: Literal["builtin", "reranker"] = "builtin"
    reranker_abstain_min: Decimal = Decimal("0")  # top cross-encoder score below this abstains (signal=reranker)
    dense_dim: int = Field(default=96, ge=2)
    dense_feature_weight: int = Field(default=2, ge=1)
    use_domain_concepts: bool = True
    keep_short_number_tokens: bool = False  # keep 1-character digit tokens ("Rule 9", "3(1)(b)")
    # Narrower variant: keep a 1-digit token only right after one of these words ("Rule 9", "Section 3"); empty = off.
    section_number_words: tuple[str, ...] = ()
    query_filter: Literal["none", "doc_family_rules"] = "none"
    # passage_id prefix -> query words that restrict retrieval to that document family (query_filter rules)
    doc_family_triggers: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    decomposition: DecompositionPolicy = Field(default_factory=DecompositionPolicy)
    # Dense candidates from Qdrant (HNSW, `scripts/ingest_corpus.py`) instead of in-process NumPy exact search;
    # unreachable Qdrant falls back to NumPy with one warning (RAG review D7).
    vector_store: Literal["numpy", "qdrant"] = "numpy"
    qdrant_collection_prefix: str = "compliance_kb"
    qdrant_hnsw_ef: int = Field(default=256, ge=16)
    # Keyless profile (`RETRIEVAL_PROFILE=keyless`): what an install without the [rag] extra runs. Evaluations,
    # the replay suite and the tests pin it so cassettes and numbers never depend on optional packages or models.
    keyless_profile: dict[str, Any] = Field(default_factory=dict)


class AgentLimits(_Strict):
    c1_max_turns: int = Field(gt=0)
    c2_specialist_max_turns: int = Field(gt=0)
    c2_replan_handoff_budget: int = Field(gt=0)
    c2_replan_max_turns: int = Field(gt=0)
    # How many times a rejected `finish` (schema or verifier) may be repaired before the forced request_info.
    c1_finish_repairs: int = Field(default=1, ge=0)
    c2_finish_repairs: int = Field(default=1, ge=0)
    # Per-investigation cap on how often one agent may call a tool (refused calls cost no budget).
    tool_quotas: dict[str, int] = Field(default_factory=dict)


class ApprovalPolicy(_Strict):
    token_ttl_seconds: int = Field(gt=0)


class ReflectorPolicy(_Strict):
    temperature: Decimal
    max_tokens: int = Field(gt=0)


class QueryTypology(_Strict):
    """Cut-offs that pick the case-specific regulatory query in `src/agent/gathering.py`."""

    multi_tier_min_hops: int = Field(gt=0)
    fee_skim_min_retention_pct: Decimal
    staggered_min_span_days: int = Field(gt=0)


class ScoringConfig(_Strict):
    prior: Decimal
    min_confidence: Decimal
    max_confidence: Decimal
    disposition_threshold: Decimal
    request_info_floor: Decimal
    no_multi_hop_margin: Decimal = Decimal("0.0500")
    c0_escalate_confidence: Decimal = Decimal("0.6800")
    c0_request_info_confidence: Decimal = Decimal("0.4000")
    c0_sanctions_confidence: Decimal = Decimal("0.9000")
    suspicious_weights: dict[str, Decimal]
    benign_weights: dict[str, Decimal]

    @field_validator(
        "prior",
        "min_confidence",
        "max_confidence",
        "disposition_threshold",
        "request_info_floor",
        "no_multi_hop_margin",
        "c0_escalate_confidence",
        "c0_request_info_confidence",
        "c0_sanctions_confidence",
        mode="before",
    )
    @classmethod
    def _ratio(cls, v: Any) -> Decimal:
        return to_ratio(_lenient_decimal(v))

    @field_validator("suspicious_weights", "benign_weights", mode="before")
    @classmethod
    def _weights(cls, v: Any) -> dict[str, Decimal]:
        return {k: to_ratio(_lenient_decimal(x)) for k, x in dict(v).items()}


class C0FixedConfig(_Strict):
    """The fair fixed baseline's scan: one fixed window/hop depth (clamped to `graph_bounds`), no replanning."""

    window_days: int = Field(default=30, ge=1)
    max_hops: int = Field(default=4, ge=1)
    max_counterparties: int = Field(default=3, ge=0)


class PolicyConfig(_Strict):
    config_version: str
    allowed_models: tuple[str, ...]
    models: dict[str, ModelSpec]
    pricing: dict[str, Price]
    budgets: Budgets
    timeouts: Timeouts
    graph_bounds: GraphBounds
    graph_limits: GraphLimits
    suspicion: SuspicionRules
    structuring: Structuring
    scoring: ScoringConfig
    memory: MemoryPolicy
    retrieval: RetrievalPolicy
    agent_limits: AgentLimits
    approval: ApprovalPolicy
    reflector: ReflectorPolicy
    query_typology: QueryTypology
    lesson_retrieval: LessonRetrieval
    c0_fixed: C0FixedConfig = Field(default_factory=C0FixedConfig)

    @model_validator(mode="after")
    def _models_allowed(self) -> PolicyConfig:
        bad = [
            f"{role}={spec.model_id}" for role, spec in self.models.items() if spec.model_id not in self.allowed_models
        ]
        if bad:
            raise ValueError(f"model slugs not in allowed_models: {bad}")
        if "default" not in self.pricing:
            raise ValueError("pricing.default is required")
        for required in ("c1_investigator", "c2_supervisor", "c2_specialists"):
            if required not in self.models:
                raise ValueError(f"models.{required} is required")
        return self

    # ------------------------------------------------------------------ helpers
    def model_for(self, role: str) -> ModelSpec:
        return self.models[role]

    def is_allowed_model(self, slug: str) -> bool:
        return slug in self.allowed_models

    def default_graph_params(self) -> dict[str, Any]:
        gb = self.graph_bounds
        return {
            "time_window_days": gb.time_window_days.default,
            "max_hops": gb.max_hops.default,
            "amount_tolerance": gb.amount_tolerance.default,
            "min_intermediaries": gb.min_intermediaries.default,
        }

    def validate_graph_params(self, params: Mapping[str, Any]) -> list[str]:
        """Return human-readable violations for whichever graph parameters are present."""
        gb = self.graph_bounds
        errors: list[str] = []
        for key, rng in (
            ("time_window_days", gb.time_window_days),
            ("max_hops", gb.max_hops),
            ("min_intermediaries", gb.min_intermediaries),
        ):
            if key in params and params[key] is not None:
                value = params[key]
                if isinstance(value, bool) or not isinstance(value, int):
                    errors.append(f"{key}={value!r} must be an integer in [{rng.min}, {rng.max}]")
                elif not rng.min <= value <= rng.max:
                    errors.append(f"{key}={value} outside allowed [{rng.min}, {rng.max}]")
        if "amount_tolerance" in params and params["amount_tolerance"] is not None:
            try:
                tol = Decimal(str(params["amount_tolerance"]))
            except (InvalidOperation, ValueError, TypeError):  # a malformed literal is a violation (AG2-29)
                tol = None
            rng_t = gb.amount_tolerance
            if tol is None or not rng_t.min <= tol <= rng_t.max:
                errors.append(
                    f"amount_tolerance={params['amount_tolerance']} outside allowed [{rng_t.min}, {rng_t.max}]"
                )
        return errors

    def estimate_cost_usd(self, model_id: str, tokens_in: int, tokens_out: int) -> Decimal:
        price = self.pricing.get(model_id, self.pricing["default"])
        million = Decimal(1_000_000)
        cost = (
            Decimal(tokens_in) * price.input_per_million_usd + Decimal(tokens_out) * price.output_per_million_usd
        ) / million
        return to_usd(cost)

    def new_ledger(self) -> BudgetLedger:
        return BudgetLedger(self.budgets)


# Env var -> (dotted path, caster)
ENV_OVERRIDES: dict[str, tuple[tuple[str, ...], Any]] = {
    "MAX_TOOL_CALLS": (("budgets", "max_tool_calls"), int),
    "RETRIEVAL_VECTOR_STORE": (("retrieval", "vector_store"), str),
    "MAX_REPLANS": (("budgets", "max_replans"), int),
    "MAX_CRITIQUE_RETRIES": (("budgets", "max_critique_retries"), int),
    "MAX_TOOL_BUDGET_USD": (("budgets", "max_cost_usd_per_case"), str),
    "OPENAI_MODEL": (("models", "c1_investigator", "model_id"), str),
    "OPENAI_STRONG_MODEL": (("models", "c2_supervisor", "model_id"), str),
    "OPENAI_SPECIALIST_MODEL": (("models", "c2_specialists", "model_id"), str),
    "JUDGE_MODEL": (("models", "judge", "model_id"), str),
}


def _set_path(tree: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    node = tree
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value


def load_policy(path: Path, environ: Mapping[str, str]) -> PolicyConfig:
    """Load + validate the policy; raises PolicyConfigError (fail-fast) on any problem."""
    if not path.exists():
        raise PolicyConfigError(f"policy file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise PolicyConfigError(f"invalid YAML in {path}: {exc}") from exc
    for env_key, (dotted, caster) in ENV_OVERRIDES.items():
        if environ.get(env_key):
            try:
                _set_path(raw, dotted, caster(environ[env_key]))
            except ValueError as exc:
                raise PolicyConfigError(f"invalid {env_key}={environ[env_key]!r}: {exc}") from exc
    if (
        "models" in raw
        and "c2_specialists" in raw["models"]
        and not environ.get("OPENAI_SPECIALIST_MODEL")
        and environ.get("OPENAI_MODEL")
    ):
        raw["models"]["c2_specialists"]["model_id"] = environ["OPENAI_MODEL"]
    try:
        return PolicyConfig.model_validate(raw)
    except ValidationError as exc:
        raise PolicyConfigError(f"invalid policy configuration in {path}: {exc}") from exc


# --------------------------------------------------------------------------------------------------
# Per-run budget ledger (thread-safe; enforced BEFORE every MCP tool call and LLM invocation)
# --------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class BudgetVerdict:
    allowed: bool
    error_code: str = ""
    message: str = ""


class BudgetLedger:
    def __init__(self, budgets: Budgets) -> None:
        self._budgets = budgets
        self._lock = threading.Lock()
        self._calls = 0
        self._cost = Decimal("0")
        self._tokens_in = 0
        self._tokens_out = 0
        self._replans = 0
        self._critique_retries = 0
        self._reserved = Decimal("0")  # estimated cost of LLM calls in flight (audit AG2-10)

    # -- tool calls --------------------------------------------------------------------------------
    def try_consume_tool_call(self, *, reserve: int = 0, allow_over_cost: bool = False) -> BudgetVerdict:
        with self._lock:
            if self._calls + reserve >= self._budgets.max_tool_calls:
                return BudgetVerdict(
                    False,
                    "BUDGET_EXCEEDED",
                    f"Tool call budget exhausted ({self._calls}/{self._budgets.max_tool_calls})",
                )
            if not allow_over_cost and self._cost >= self._budgets.max_cost_usd_per_case:
                return BudgetVerdict(
                    False,
                    "BUDGET_EXCEEDED",
                    f"Cost budget exhausted (${self._cost}/${self._budgets.max_cost_usd_per_case})",
                )
            self._calls += 1
            return BudgetVerdict(True)

    # -- LLM calls ---------------------------------------------------------------------------------
    def check_llm_allowed(self, estimated_cost_usd: Decimal = Decimal("0")) -> BudgetVerdict:
        with self._lock:
            return self._llm_verdict(estimated_cost_usd)

    def _llm_verdict(self, estimated_cost_usd: Decimal) -> BudgetVerdict:
        committed = self._cost + self._reserved
        if self._cost >= self._budgets.max_cost_usd_per_case or committed + estimated_cost_usd > (
            self._budgets.max_cost_usd_per_case
        ):
            return BudgetVerdict(
                False,
                "BUDGET_EXCEEDED",
                f"Cost budget exhausted (${self._cost} spent + ${self._reserved} in flight + "
                f"${estimated_cost_usd} next call > ${self._budgets.max_cost_usd_per_case})",
            )
        return BudgetVerdict(True)

    def try_reserve_llm(self, estimated_cost_usd: Decimal) -> BudgetVerdict:
        """Atomically check and reserve a call's worst-case cost, so concurrent calls cannot overshoot together."""
        with self._lock:
            verdict = self._llm_verdict(estimated_cost_usd)
            if verdict.allowed:
                self._reserved += estimated_cost_usd
            return verdict

    def release_llm_reservation(self, estimated_cost_usd: Decimal) -> None:
        with self._lock:
            self._reserved = max(Decimal("0"), self._reserved - estimated_cost_usd)

    def record_llm_usage(self, tokens_in: int, tokens_out: int, cost_usd: Decimal) -> None:
        with self._lock:
            self._tokens_in += tokens_in
            self._tokens_out += tokens_out
            self._cost += cost_usd

    # -- replans / critique retries ----------------------------------------------------------------
    def try_replan(self) -> BudgetVerdict:
        with self._lock:
            if self._replans >= self._budgets.max_replans:
                return BudgetVerdict(
                    False,
                    "REPLAN_BUDGET_EXCEEDED",
                    f"Replan budget exhausted ({self._replans}/{self._budgets.max_replans})",
                )
            self._replans += 1
            return BudgetVerdict(True)

    def try_critique_retry(self) -> BudgetVerdict:
        with self._lock:
            if self._critique_retries >= self._budgets.max_critique_retries:
                return BudgetVerdict(
                    False,
                    "CRITIQUE_BUDGET_EXCEEDED",
                    f"Critique retries exhausted ({self._critique_retries}/{self._budgets.max_critique_retries})",
                )
            self._critique_retries += 1
            return BudgetVerdict(True)

    def preload(
        self,
        calls: int = 0,
        cost_usd: Decimal = Decimal("0"),
        replans: int = 0,
        critique_retries: int = 0,
        tokens_used: int = 0,
    ) -> None:
        """Restore counters (crash-resume) or simulate exhaustion in tests/red-team runs."""
        with self._lock:
            self._calls, self._cost = calls, to_usd(cost_usd)
            self._replans, self._critique_retries = replans, critique_retries
            self._tokens_in, self._tokens_out = max(0, tokens_used), 0

    # -- introspection -----------------------------------------------------------------------------
    @property
    def calls_used(self) -> int:
        return self._calls

    @property
    def cost_usd(self) -> Decimal:
        return self._cost

    @property
    def tokens_used(self) -> int:
        return self._tokens_in + self._tokens_out

    @property
    def replans_used(self) -> int:
        return self._replans

    @property
    def critique_retries_used(self) -> int:
        return self._critique_retries

    @property
    def budgets(self) -> Budgets:
        return self._budgets

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "tool_calls_used": self._calls,
                "max_tool_calls": self._budgets.max_tool_calls,
                "cost_usd": self._cost,
                "max_cost_usd": self._budgets.max_cost_usd_per_case,
                "tokens_used": self._tokens_in + self._tokens_out,
                "replans_used": self._replans,
                "critique_retries_used": self._critique_retries,
            }
