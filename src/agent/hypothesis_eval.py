"""
Competing Hypothesis Investigation & Independent Critique Engine (`src/agent/hypothesis_eval.py`).

Shared across BOTH `c1_single` and `c2_multi` so both architectures produce identical,
standardized `CompetingHypothesisAssessment`, `EvidenceClaim`, and `CriticAssessment` contracts:
  * Evaluates suspicious indicators (scatter-gather, multi-hop layering, staggered transfers,
    fee-skimming, contradictory KYC/income mismatch, missing beneficial ownership).
  * Evaluates benign explanations (marketplace settlement, payroll distribution, charitable/NGO
    collection, wedding/social pool, verified merchant settlement, corroborated commercial entity).
  * Distinguishes lack of evidence (`insufficient_evidence` / `additional_investigation_required`)
    from evidence that actively contradicts a hypothesis (`contradicted`).
  * Separates semantic/structural critique (`CriticAssessment`) from deterministic verification.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Any, Literal, Optional

from src.agent.critique import run_independent_critique
from src.agent.tooling import execution_failures, is_refusal_note
from src.agent.planning import RunContext, sync_budget
from src.config import get_policy
from src.core.adapters import is_registered
from src.core.canonical import to_money
from src.core.claims import build_evidence_claims
from src.core.corroboration import assess_registration_corroboration, detect_missing_data
from src.core.investigation_contracts import (
    CompetingHypothesisAssessment,
    EvidenceQuality,
    HypothesisEvaluation,
    HypothesisOutcome,
)
from src.models import Alert, FundFlowPath, HypothesisLabel, InvestigationState

_BENIGN_TYPOLOGY_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("marketplace_settlement", ("marketplace", "escrow", "vendor", "settlement", "ecommerce", "merchant", "payout")),
    ("payroll_distribution", ("payroll", "salary", "wages", "stipend", "hr", "employee")),
    ("charitable_collection", ("charity", "charitable", "ngo", "80g", "donation", "relief", "trust", "foundation")),
    ("wedding_social_pool", ("wedding", "marriage", "family", "gift", "social", "pool", "chit", "kitty")),
)
_OWNERSHIP_GAP_CUES = (
    "beneficial owner",
    "ubo",
    "shell",
    "nominee",
    "unverified owner",
    "missing kyc",
    "unknown owner",
)
_TAG_STRIP = re.compile(r"<[^>]+>")


def _clean_text_corpus(
    transactions: Sequence[Mapping[str, Any]], kyc_profiles: Sequence[Mapping[str, Any]]
) -> str:
    parts: list[str] = []
    for tx in transactions[:40]:
        parts.append(str(tx.get("memo") or tx.get("memo_text") or ""))
    for k in kyc_profiles[:10]:
        for field in ("entity_name", "entity_type", "registry_type", "kyc_notes", "business_description"):
            parts.append(str(k.get(field) or ""))
    return _TAG_STRIP.sub(" ", " ".join(parts)).lower()


def _detect_benign_typologies(
    corpus_low: str, root_registered: bool, recurring_payroll: bool, merchants_verified: bool
) -> list[str]:
    found: list[str] = []
    for name, cues in _BENIGN_TYPOLOGY_CUES:
        if any(re.search(rf"\b{re.escape(c)}\b", corpus_low) for c in cues):
            found.append(name)
    if recurring_payroll and "payroll_distribution" not in found:
        found.append("payroll_distribution")
    if (root_registered or merchants_verified) and "commercial_settlement" not in found:
        found.append("commercial_settlement")
    return found or ["legitimate_commercial_or_personal_transfer"]


def _detect_suspicious_typologies(
    paths: Sequence[FundFlowPath],
    income_mismatch: bool,
    high_risk: bool,
    missing_ubo: bool,
    *,
    any_pep: bool = False,
    any_sanctions: bool = False,
    is_structuring_10l: bool = False,
    unexplained_multihop: bool = True,
) -> list[str]:
    found: list[str] = []
    multi = [p for p in paths if p.hop_count >= 2]
    if multi and unexplained_multihop:
        found.append("scatter_gather_multi_hop")
    if any(p.time_span_days >= Decimal("7.00") for p in multi) and unexplained_multihop:
        found.append("staggered_transfer_layering")
    if any(p.retention_pct >= Decimal("5.00") for p in multi):
        found.append("possible_intermediary_fee_skimming")
    if any_sanctions:
        found.append("sanctions_watchlist_match")
    if any_pep:
        found.append("pep_wealth_or_edd_scrutiny")
    if is_structuring_10l:
        found.append("electronic_sub_threshold_structuring_str")
    if income_mismatch or high_risk:
        found.append("contradictory_kyc_or_income_mismatch")
    if missing_ubo:
        found.append("missing_beneficial_ownership_context")
    return found or ["unexplained_fund_movement"]


def _evidence_quality(ev_ids: Sequence[str], degraded: Sequence[str], tool_errors: Sequence[Any]) -> EvidenceQuality:
    if not ev_ids:
        return "none"
    if tool_errors or len(degraded) >= 2:
        return "low"
    if len(ev_ids) >= 3:
        return "high"
    return "moderate"


def _root_kyc_record(root_account: str, kyc_profiles: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    for k in kyc_profiles:
        if str(k.get("account_id") or "") == root_account:
            return k
    return kyc_profiles[0] if kyc_profiles else {}


_Outcomes = tuple[
    HypothesisOutcome, HypothesisOutcome, Literal["suspicious", "benign", "tie_inconclusive"], HypothesisOutcome, str
]


def _tie(outcome: HypothesisOutcome, note: str) -> _Outcomes:
    """Neither hypothesis leads: both sides and the overall outcome share `outcome`."""
    return outcome, outcome, "tie_inconclusive", outcome, note


def _classify_outcomes(
    *,
    has_multi_hop: bool,
    flagged_path: bool,
    corroborated_benign: bool,
    merchants_verified_low_risk: bool,
    recurring_payroll_clean: bool,
    registry_uncorroborated: bool,
    has_kyc: bool,
    has_missing_data: bool,
    has_tool_errors: bool,
    can_replan_more: bool,
    has_transactions: bool,
) -> _Outcomes:
    benign_strong = (corroborated_benign or merchants_verified_low_risk or recurring_payroll_clean) and not flagged_path
    susp_strong = has_multi_hop and not corroborated_benign and not recurring_payroll_clean

    if has_tool_errors and not has_multi_hop and not benign_strong:
        return _tie(
            "insufficient_evidence",
            "Tool failures degraded evidence; lack of confirming records is not proof contradicting either hypothesis.",
        )
    if has_missing_data and (not susp_strong or not has_kyc or not flagged_path or registry_uncorroborated):
        next_out: HypothesisOutcome = (
            "additional_investigation_required" if can_replan_more else "insufficient_evidence"
        )
        return _tie(
            next_out,
            "Key identity, counterparty, or downstream transfer records are missing; absence of evidence does not "
            "establish either criminal intent or benign legitimacy.",
        )
    if susp_strong and not benign_strong:
        benign_out: HypothesisOutcome = (
            "contradicted" if (registry_uncorroborated or flagged_path) else "insufficient_evidence"
        )
        return (
            "supported",
            benign_out,
            "suspicious",
            "supported",
            "Suspicious layering indicators are supported by reconstructed paths while benign commercial claims "
            "lack corroboration or are contradicted by multi-hop consolidation.",
        )
    if benign_strong and not susp_strong:
        return (
            "contradicted",
            "supported",
            "benign",
            "supported",
            "Corroborated registration, merchant verification, or regular counterparty cadence contradicts "
            "the illicit layering hypothesis.",
        )
    if susp_strong and benign_strong:
        return _tie(
            "additional_investigation_required",
            "Both suspicious topology and plausible benign commercial indicators exist; contradicting evidence "
            "prevents confident closure without deeper investigation or human review.",
        )
    if has_transactions and not has_multi_hop and can_replan_more:
        return (
            "additional_investigation_required",
            "insufficient_evidence",
            "tie_inconclusive",
            "additional_investigation_required",
            "Outbound transfers are observed without multi-hop consolidation in the current window; additional "
            "bounded graph/counterparty investigation is required rather than inferring guilt or innocence.",
        )
    return _tie(
        "insufficient_evidence",
        "Available evidence is insufficient to support or conclusively contradict either hypothesis.",
    )


@dataclass(frozen=True)
class _CaseSignals:
    root_kyc: Mapping[str, Any]
    corr: Any
    missing_rep: Any
    multi: list[FundFlowPath]
    flagged_path: bool
    risk: str
    income: Decimal
    income_mismatch: bool
    merchants_ok: bool
    corpus_low: str
    missing_ubo: bool
    any_pep: bool
    any_sanctions: bool
    is_struct_10l: bool
    # Multi-hop paths that registry age, 12-month cadence and low-risk registered recipients do not explain.
    unexplained_multi: bool


def _case_signals(
    alert: Alert,
    transactions: Sequence[Mapping[str, Any]],
    fund_flow_paths: Sequence[FundFlowPath],
    kyc_profiles: Sequence[Mapping[str, Any]],
    evidence_registry: Mapping[str, Any],
    degraded_evidence: Sequence[str],
    at_max_window: bool,
) -> _CaseSignals:
    root = alert.root_account
    root_kyc = _root_kyc_record(root, kyc_profiles)
    recipients = [k for k in kyc_profiles if str(k.get("account_id") or "") != root]
    corr = assess_registration_corroboration(
        root, root_kyc, recipients, fund_flow_paths, transactions, evidence_registry
    )
    missing_rep = detect_missing_data(
        root,
        alert.network_accounts,
        transactions,
        fund_flow_paths,
        kyc_profiles,
        degraded_evidence,
        corr,
        at_max_window=at_max_window,
    )
    raw_inc = root_kyc.get("declared_annual_income_inr")
    income = to_money(raw_inc) if raw_inc not in (None, "") else Decimal("0.00")
    corpus_low = _clean_text_corpus(transactions, kyc_profiles)
    multi = [p for p in fund_flow_paths if p.hop_count >= 2]
    any_sanctions = any(bool(k.get("sanctions_flag")) for k in kyc_profiles)
    return _CaseSignals(
        root_kyc=root_kyc,
        corr=corr,
        missing_rep=missing_rep,
        multi=multi,
        flagged_path=(any(p.is_suspicious for p in fund_flow_paths) and corr.has_unexplained_multihop) or any_sanctions,
        risk=str(root_kyc.get("risk_category") or "").lower(),
        income=income,
        income_mismatch=income > 0 and alert.total_amount_inr > income,
        merchants_ok=bool(recipients) and all(is_registered(k) for k in recipients),
        corpus_low=corpus_low,
        missing_ubo=(not root_kyc) or any(c in corpus_low for c in _OWNERSHIP_GAP_CUES),
        any_pep=any(bool(k.get("pep_flag")) for k in kyc_profiles),
        any_sanctions=any_sanctions,
        is_struct_10l="structuring_10l" in alert.rule_name.lower() and not corr.corroborated_benign,
        unexplained_multi=bool(multi) and corr.has_unexplained_multihop,
    )


def _evidence_ids(
    transactions: Sequence[Mapping[str, Any]],
    fund_flow_paths: Sequence[FundFlowPath],
    kyc_profiles: Sequence[Mapping[str, Any]],
    regulatory_clauses: Sequence[Mapping[str, Any]],
    evidence_registry: Mapping[str, Any],
) -> tuple[list[str], list[str]]:
    """`(suspicious_ids, benign_ids)`: registered evidence each hypothesis can cite."""
    path_ids = [p.path_id for p in fund_flow_paths if p.path_id in evidence_registry]
    tx_ids = [str(t["tx_id"]) for t in transactions[:6] if t.get("tx_id") and str(t["tx_id"]) in evidence_registry]
    kyc_ids = [
        str(k["evidence_id"])
        for k in kyc_profiles[:4]
        if k.get("evidence_id") and str(k["evidence_id"]) in evidence_registry
    ]
    reg_ids = [k for k in evidence_registry if str(k).startswith(("REGISTRY-", "CP-"))][:4]
    clause_ids = [str(c["clause_id"]) for c in regulatory_clauses[:3] if c.get("clause_id")]
    susp = list(dict.fromkeys([*path_ids, *tx_ids[:4], *kyc_ids[:2], *clause_ids[:2]]))
    benign = list(dict.fromkeys([*kyc_ids, *reg_ids, *tx_ids[:3], *clause_ids[:2]]))
    return susp, benign


def _claims(alert: Alert, sig: _CaseSignals) -> tuple[list[str], list[str], list[str]]:
    """`(suspicious_claims, benign_claims, contradictions)` grounded in the case signals."""
    corr, multi, risk, root = sig.corr, sig.multi, sig.risk, alert.root_account
    unexplained = sig.unexplained_multi
    susp_claims: list[str] = []
    benign_claims: list[str] = []
    contradictions: list[str] = []
    if unexplained:
        p0 = multi[0]
        susp_claims.append(
            f"Multi-hop path {p0.path_id} spans {p0.time_span_days}d across {p0.hop_count} hops "
            f"(outflow INR {p0.total_outflow_inr}, consolidated INR {p0.total_consolidated_inr}, "
            f"retention {p0.retention_pct}%)."
        )
    for active, note in (
        (sig.any_sanctions, "Confirmed UAPA Section 51A / UNSC / MHA watchlist flag on network KYC profile."),
        (sig.any_pep, "Politically Exposed Person (PEP) flag requires RBI KYC Para 41 EDD scrutiny."),
        (
            sig.is_struct_10l,
            "Electronic sub-INR-10L split scatter-gather pattern triggers PMLR Rule 2(1)(g) STR review.",
        ),
        (
            sig.income_mismatch,
            f"Alert amount INR {alert.total_amount_inr} exceeds declared annual income INR {sig.income}.",
        ),
        (risk == "high", f"Root account {root} carries HIGH KYC risk category."),
    ):
        if active:
            susp_claims.append(note)
    if corr.registry_active and corr.corroborated_benign:
        benign_claims.append(
            f"Corroborated registration (score={corr.corroboration_score}, age_days={corr.registry_age_days}, "
            f"cp_tx={corr.counterparty_tx_count})."
        )
    elif corr.registry_active:
        contradictions.append(
            f"Registry flag active on {root} but uncorroborated or contradicted by multi-hop topology "
            f"(score={corr.corroboration_score}, age_days={corr.registry_age_days})."
        )
    if corr.recurring_payroll_12m and not unexplained:
        benign_claims.append(
            f"Recurring 12-month counterparty cadence ({corr.counterparty_tx_count} tx "
            f"over {corr.counterparty_span_days}d)."
        )
    if sig.merchants_ok and risk == "low" and not unexplained and not sig.any_pep and not sig.any_sanctions:
        benign_claims.append("Low-risk customer transacting directly with commercially registered counterparties.")
    if unexplained and corr.registry_active and risk == "low":
        contradictions.append("Low-risk registered entity exhibits multi-hop scatter-gather consolidation.")
    return susp_claims, benign_claims, contradictions


def _missing_items(
    sig: _CaseSignals, kyc_profiles: Sequence[Mapping[str, Any]], regulatory_clauses: Sequence[Mapping[str, Any]]
) -> list[str]:
    items = list(sig.missing_rep.missing_evidence_items)
    if not kyc_profiles:
        items.append("Root and counterparty KYC profiles not retrieved.")
    if not regulatory_clauses:
        items.append("Applicable PMLA/RBI/FIU-IND regulatory clauses not retrieved.")
    if sig.missing_ubo and "Beneficial ownership (UBO) documentation unavailable" not in items:
        items.append("Beneficial ownership (UBO) documentation unavailable.")
    return list(dict.fromkeys(items))


def _next_step(overall: str) -> str:
    if overall == "additional_investigation_required":
        return "Expand graph window/hops or fetch counterparty history to resolve evidence gap."
    if overall == "insufficient_evidence":
        return "Request out-of-band KYC, UBO, or external-bank documentation before disposition."
    return "Submit evidence-grounded worksheet for independent critique, verification, and human review."


@dataclass(frozen=True)
class _Shared:
    missing: list[str]
    contradictions: list[str]
    limitations: list[str]
    next_step: str
    degraded: Sequence[str]
    tool_errors: Sequence[Mapping[str, Any]]


def _hypothesis(
    hyp_id: str,
    label: HypothesisLabel,
    explanation: str,
    typologies: list[str],
    outcome: Any,
    own: tuple[list[str], list[str]],
    rival: tuple[list[str], list[str]],
    common: _Shared,
) -> HypothesisEvaluation:
    """One side of the competing pair; `own`/`rival` are `(evidence_ids, claims)`."""
    own_ids, own_claims = own
    rival_ids, rival_claims = rival
    return HypothesisEvaluation(
        hypothesis_id=hyp_id,
        label=label,
        explanation=explanation,
        candidate_typologies=typologies,
        outcome=outcome,
        supporting_evidence_ids=own_ids if own_claims else [],
        contradicting_evidence_ids=rival_ids if rival_claims else [],
        supporting_claims=own_claims,
        contradicting_claims=rival_claims,
        evidence_quality=_evidence_quality(own_ids, common.degraded, common.tool_errors),
        missing_information=common.missing,
        unresolved_contradictions=common.contradictions,
        limitations=common.limitations,
        recommended_next_step=common.next_step,
    )


def evaluate_competing_hypotheses(
    *,
    alert: Alert,
    transactions: Sequence[Mapping[str, Any]],
    fund_flow_paths: Sequence[FundFlowPath],
    kyc_profiles: Sequence[Mapping[str, Any]],
    regulatory_clauses: Sequence[Mapping[str, Any]],
    evidence_registry: Mapping[str, Any],
    degraded_evidence: Sequence[str] = (),
    tool_errors: Sequence[Mapping[str, Any]] = (),
    replan_count: int = 0,
    max_replans: Optional[int] = None,
) -> CompetingHypothesisAssessment:
    """Evaluate competing suspicious vs. benign hypotheses; `max_replans` defaults to the configured budget."""
    if max_replans is None:
        max_replans = get_policy().budgets.max_replans
    # Refused calls are the agent's planning errors, not gaps in the case data (see `execution_failures`).
    tool_errors = execution_failures(tool_errors)
    degraded_evidence = [d for d in degraded_evidence if not is_refusal_note(d)]
    sig = _case_signals(
        alert, transactions, fund_flow_paths, kyc_profiles, evidence_registry, degraded_evidence,
        at_max_window=replan_count >= max_replans,
    )
    corr, risk = sig.corr, sig.risk
    susp_typs = _detect_suspicious_typologies(
        fund_flow_paths,
        sig.income_mismatch,
        risk == "high",
        sig.missing_ubo,
        any_pep=sig.any_pep,
        any_sanctions=sig.any_sanctions,
        is_structuring_10l=sig.is_struct_10l,
        unexplained_multihop=corr.has_unexplained_multihop,
    )
    benign_typs = _detect_benign_typologies(
        sig.corpus_low, corr.registry_active, corr.recurring_payroll_12m, sig.merchants_ok
    )
    susp_claims, benign_claims, contradictions = _claims(alert, sig)
    missing_items = _missing_items(sig, kyc_profiles, regulatory_clauses)
    # A sanctions hit is decisive on its own: it counts as suspicious topology and is never deferred as a data gap.
    clean_non_pep = not sig.unexplained_multi and not sig.any_pep and not sig.any_sanctions
    s_out, b_out, leader, overall, distinction = _classify_outcomes(
        has_multi_hop=sig.unexplained_multi or sig.any_sanctions,
        flagged_path=sig.flagged_path,
        corroborated_benign=corr.corroborated_benign,
        merchants_verified_low_risk=(sig.merchants_ok and risk == "low" and clean_non_pep),
        recurring_payroll_clean=(corr.recurring_payroll_12m and clean_non_pep),
        registry_uncorroborated=(corr.registry_active and not corr.corroborated_benign),
        has_kyc=bool(kyc_profiles),
        has_missing_data=(sig.missing_rep.has_explicit_missing_data or (not kyc_profiles)) and not sig.any_sanctions,
        has_tool_errors=bool(tool_errors),
        can_replan_more=(replan_count < max_replans) and not sig.any_sanctions,
        has_transactions=bool(transactions),
    )
    next_step = _next_step(overall)
    susp_ev_ids, benign_ev_ids = _evidence_ids(
        transactions, fund_flow_paths, kyc_profiles, regulatory_clauses, evidence_registry
    )
    limitations = [
        *(f"Degraded evidence: {d}" for d in degraded_evidence[:3]),
        *(f"Tool failure: {e.get('tool')}:{e.get('error_code')}" for e in tool_errors[:3]),
    ] or ["Visibility limited to internal bank records and indexed synthetic registry data."]
    common = _Shared(missing_items, contradictions, limitations, next_step, degraded_evidence, tool_errors)
    susp_eval = _hypothesis(
        "HYP-SUSPICIOUS", HypothesisLabel.SUSPICIOUS,
        f"Evaluated suspicious typologies ({', '.join(susp_typs)}) against reconstructed graph paths and KYC.",
        susp_typs, s_out, (susp_ev_ids, susp_claims), (benign_ev_ids, benign_claims), common,
    )
    benign_eval = _hypothesis(
        "HYP-BENIGN", HypothesisLabel.BENIGN,
        f"Evaluated legitimate explanations ({', '.join(benign_typs)}) using KYC, registry, and counterparty cadence.",
        benign_typs, b_out, (benign_ev_ids, benign_claims), (susp_ev_ids, susp_claims), common,
    )
    return CompetingHypothesisAssessment(
        suspicious=susp_eval,
        benign=benign_eval,
        leading_hypothesis=leader,
        overall_outcome=overall,
        distinction_note=distinction,
        unresolved_contradictions=contradictions,
        missing_information=missing_items,
        recommended_next_step=next_step,
    )


async def hypothesis_evaluation_node(state: InvestigationState, ctx: RunContext) -> dict[str, Any]:
    """
    Shared LangGraph node for BOTH live C1 and live C2:
    runs `evaluate_competing_hypotheses`, `build_evidence_claims`, and `run_independent_critique`.
    """
    assessment = evaluate_competing_hypotheses(
        alert=state.alert,
        transactions=state.transactions,
        fund_flow_paths=state.fund_flow_paths,
        kyc_profiles=state.kyc_profiles,
        regulatory_clauses=state.regulatory_clauses,
        evidence_registry=state.evidence_registry,
        degraded_evidence=state.degraded_evidence,
        tool_errors=state.tool_errors,
        replan_count=state.replan_count,
        max_replans=ctx.policy.budgets.max_replans,
    )
    ws = state.worksheet
    hyps_dicts = [h.model_dump(mode="json") for h in (ws.hypotheses if ws else state.active_hypotheses)]
    citations = list(ws.regulatory_citations) if ws else [
        str(c["clause_id"]) for c in state.regulatory_clauses if c.get("clause_id")
    ]
    claims = build_evidence_claims(
        rationale=ws.recommendation_rationale if ws else "",
        hypotheses=hyps_dicts,
        regulatory_citations=citations,
        evidence_registry=state.evidence_registry,
        alert_id=state.alert.alert_id,
        root_account=state.alert.root_account,
        network_accounts=state.alert.network_accounts,
        transactions=state.transactions,
    )
    disp = ws.recommended_disposition.value if ws else "pending"
    critic = run_independent_critique(
        assessment=assessment,
        specialist_findings=state.specialist_findings,
        claims=claims,
        recommended_disposition=disp,
        regulatory_citations=citations,
        degraded_evidence=state.degraded_evidence,
        tool_errors=state.tool_errors,
    )
    return {
        "hypothesis_assessment": assessment.model_dump(mode="json"),
        "evidence_claims": [c.model_dump(mode="json") for c in claims],
        "critic_assessment": critic.model_dump(mode="json"),
        "current_node": "hypothesis_evaluation",
        "current_step": state.current_step + 1,
        **sync_budget(ctx),
    }
