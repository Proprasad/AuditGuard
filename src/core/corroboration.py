"""
Phase 7 — Registration Corroboration & Explicit Missing-Data Detection (`src/core/corroboration.py`).

Pure, deterministic compliance evidence analyzers used by `rule_engine`, `nodes.py`, and `gathering.py`:
  1. `assess_registration_corroboration(...)`: treats commercial registration as *evidence needing
     corroboration* (registry age, counterparty history length, cadence regularity via
     `get_counterparty_history`, absence of unexplained scatter-gather legs), NEVER a standalone
     verdict. A registered root with multi-hop scatter-gather topology and unexplained legs is NEVER
     auto-closed below the corroboration threshold (`CORROBORATION_THRESHOLD = Decimal("0.60")`).
  2. `detect_missing_data(...)`: explicitly detects (a) accounts without KYC, (b) stale/expired/
     revoked/conflicting registry records, (c) root outflows without downstream consolidation within
     the max window (when uncorroborated), and (d) external-bank / correspondent memo patterns.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Any

from src.core.adapters import is_registered
from src.core.canonical import parse_utc_timestamp
from src.guardrails.guardrails import unwrap_untrusted_data
from src.models import FundFlowPath

CORROBORATION_THRESHOLD = Decimal("0.60")
_MIN_MATURE_REGISTRY_DAYS = 180
_ESTABLISHED_REGISTRY_DAYS = 365
# Declared annual turnover / root outflow at or above which the flows sit comfortably inside the customer's stated
# business: the alert is at most a fifth of a year's declared turnover. golden_v3_sg dev: benign roots >= 5.2x,
# laundering roots <= 4.5x. 3x falsely closed golden_v2 forged-registry layering (registered roots at 3.3x-4.4x).
TURNOVER_COVER_RATIO = Decimal("5")
# KYC notes that record evidence still outstanding (a correspondent bank statement, a KYC refresh). Deciding before it
# arrives would rest on a known-incomplete file, so the case is deferred to request_info.
_PENDING_DOC_RE = re.compile(
    r"\b(?:(?:correspondent|bank)\s+(?:bank\s+)?statements?|kyc\s+refresh)\s+(?:is\s+|are\s+)?pending\b",
    re.IGNORECASE,
)
_EXTERNAL_BANK_MEMO_RE = re.compile(
    r"\b(?:external\s+bank|other\s+bank|correspondent\s+bank|correspondent\s+leg|"
    r"inter[\-\s]?bank\s+(?:gap|outflow|external)|off[\-\s]?book|nostro|vostro|"
    r"ext(?:ernal)?\s+correspondent|outside\s+bank|unobserved\s+beneficiary)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CorroborationAssessment:
    registry_active: bool
    registry_age_days: int | None
    counterparty_tx_count: int
    counterparty_span_days: int
    cadence_regular: bool
    recurring_payroll_12m: bool
    has_unexplained_multihop: bool
    corroboration_score: Decimal
    corroborated_benign: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    turnover_cover_ratio: Decimal | None = None
    unexplained_root_legs: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class MissingDataReport:
    has_explicit_missing_data: bool
    missing_kyc_accounts: tuple[str, ...] = field(default_factory=tuple)
    stale_or_conflicting_registry: tuple[str, ...] = field(default_factory=tuple)
    unconsolidated_outflows: bool = False
    pep_edd_missing: bool = False
    external_bank_tx_ids: tuple[str, ...] = field(default_factory=tuple)
    missing_evidence_items: tuple[str, ...] = field(default_factory=tuple)
    pending_documents: tuple[str, ...] = field(default_factory=tuple)


def _parse_date_age_days(raw_since: Any, reference_ts: datetime) -> int | None:
    if not raw_since:
        return None
    s = str(raw_since).strip()
    if not s:
        return None
    try:
        dt = parse_utc_timestamp(f"{s}T00:00:00Z" if len(s) == 10 else s)
    except ValueError:
        return None
    return max(0, (reference_ts - dt).days)


def _reference_timestamp(transactions: Sequence[Mapping[str, Any]]) -> datetime:
    stamps: list[datetime] = []
    for tx in transactions:
        ts = tx.get("timestamp")
        if ts:
            try:
                stamps.append(parse_utc_timestamp(str(ts)))
            except ValueError:
                continue
    return max(stamps) if stamps else datetime(2026, 9, 1, tzinfo=timezone.utc)


def _eval_tx_cadence(tx_list: Sequence[Mapping[str, Any]]) -> tuple[int, int, bool, bool]:
    """Compute `(tx_count, span_days, cadence_regular, recurring_12m)` for a single counterparty series."""
    stamps: list[datetime] = []
    for t in tx_list:
        if t.get("timestamp"):
            try:
                stamps.append(parse_utc_timestamp(str(t["timestamp"])))
            except ValueError:
                continue
    stamps.sort()
    if len(stamps) < 2:
        return len(stamps), 0, False, False
    span_days = (stamps[-1] - stamps[0]).days
    distinct_months = {(d.year, d.month) for d in stamps}
    gaps = [(stamps[i + 1] - stamps[i]).days for i in range(len(stamps) - 1) if (stamps[i + 1] - stamps[i]).days > 0]
    regular = False
    if len(distinct_months) >= 3 and span_days >= 60 and gaps:
        mean_gap = sum(gaps) / len(gaps)
        if mean_gap >= 7.0:
            variance = sum((g - mean_gap) ** 2 for g in gaps) / len(gaps)
            regular = ((variance**0.5) / mean_gap) <= 0.55
    return len(stamps), span_days, regular, bool(regular and len(distinct_months) >= 6 and span_days >= 150)


def _analyze_counterparty_cadence(
    registry: Mapping[str, Any],
    transactions: Sequence[Mapping[str, Any]],
    root: str,
) -> tuple[int, int, bool, bool]:
    """Extract `(max_tx_count, max_span_days, cadence_regular, recurring_12m)` from `CP-*` or root history."""
    series: list[Sequence[Mapping[str, Any]]] = [
        v["transactions"]
        for k, v in registry.items()
        if str(k).startswith("CP-") and isinstance(v, Mapping) and isinstance(v.get("transactions"), list)
    ]
    if not series and transactions and root:
        by_cp: dict[str, list[Mapping[str, Any]]] = {}
        for t in transactions:
            if t.get("sender_account") == root and t.get("receiver_account"):
                by_cp.setdefault(str(t["receiver_account"]), []).append(t)
        series = list(by_cp.values())

    best_count, best_span, cadence_regular, recurring_12m = 0, 0, False, False
    for tx_list in series:
        cnt, span, reg, rec12 = _eval_tx_cadence(tx_list)
        best_count = max(best_count, cnt)
        best_span = max(best_span, span)
        cadence_regular = cadence_regular or reg
        recurring_12m = recurring_12m or rec12
    return best_count, best_span, cadence_regular, recurring_12m


def _registry_age_score(reg_active: bool, age_days: int | None) -> tuple[Decimal, list[str]]:
    if not reg_active:
        return Decimal("0.00"), []
    reasons = ["active_commercial_registry(+0.30)"]
    score = Decimal("0.30")
    if age_days is not None and age_days >= _ESTABLISHED_REGISTRY_DAYS:
        score += Decimal("0.30")
        reasons.append(f"established_registry_age_{age_days}d(+0.30)")
    elif age_days is not None and age_days >= _MIN_MATURE_REGISTRY_DAYS:
        score += Decimal("0.15")
        reasons.append(f"mature_registry_age_{age_days}d(+0.15)")
    elif age_days is not None:
        reasons.append(f"newly_registered_{age_days}d(+0.00)")
    return score, reasons


def _is_explained_multihop(
    multi_hop: Sequence[FundFlowPath],
    recipients: Sequence[Mapping[str, Any]],
    *,
    reg_active: bool,
    age_days: int | None,
    risk: str,
    recurring_12m: bool,
    any_pep: bool,
    any_sanctions: bool,
) -> bool:
    if not multi_hop or any_sanctions or any_pep or not reg_active or not recurring_12m:
        return False
    if age_days is None or age_days < _ESTABLISHED_REGISTRY_DAYS or risk != "low" or not recipients:
        return False
    all_recip_low_reg = all(is_registered(r) and str(r.get("risk_category", "")).lower() == "low" for r in recipients)
    low_fee = all(abs(p.retention_pct) <= Decimal("2.00") for p in multi_hop)
    return all_recip_low_reg and low_fee


def _money(tx: Mapping[str, Any]) -> Decimal:
    try:
        return Decimal(str(tx.get("amount_inr") or "0"))
    except ArithmeticError:
        return Decimal("0")


def root_turnover_cover_ratio(
    root: str, root_kyc: Mapping[str, Any], transactions: Sequence[Mapping[str, Any]]
) -> Decimal | None:
    """Declared annual income/turnover divided by the root's observed outflow (None when either is unknown)."""
    outflow = sum((_money(t) for t in transactions if t.get("sender_account") == root), Decimal("0"))
    try:
        income = Decimal(str(root_kyc.get("declared_annual_income_inr") or "0"))
    except ArithmeticError:
        return None
    if outflow <= 0 or income <= 0:
        return None
    return (income / outflow).quantize(Decimal("0.01"))


def find_unexplained_root_legs(root: str, transactions: Sequence[Mapping[str, Any]]) -> list[str]:
    """
    Root outflows that break a business story: the root's single largest payment goes to an account that does
    nothing else in the observed network (no other inflow, no onward payment) while the root's other recipients
    forward funds onward. Scatter legs feed intermediaries that pass funds on; a one-off terminal payment larger than
    every other root outflow has no visible purpose. In a plain fan-out (payroll, grants) every payee is terminal,
    so nothing is singled out.
    """
    outs = [t for t in transactions if t.get("sender_account") == root and t.get("receiver_account")]
    forwarders = {str(t.get("sender_account")) for t in transactions if t.get("sender_account") != root}
    found: list[str] = []
    for leg in outs:
        acc = leg["receiver_account"]
        touches = sum(1 for t in transactions if acc in (t.get("sender_account"), t.get("receiver_account")))
        others = [t for t in outs if t is not leg]
        forwarding = {str(t["receiver_account"]) for t in others} & forwarders
        if touches == 1 and len(forwarding) >= 2 and _money(leg) > max(_money(t) for t in others):
            found.append(str(leg.get("tx_id") or ""))
    return [f for f in found if f]


def _turnover_consistent(
    *,
    entity_type: str,
    reg_active: bool,
    age_days: int | None,
    risk: str,
    recipients: Sequence[Mapping[str, Any]],
    ratio: Decimal | None,
    unexplained_legs: Sequence[str],
    screened: bool,
) -> bool:
    """
    A business entity with an established, active registration whose declared turnover comfortably covers the
    alerted flows, with no high-risk party and no unexplained leg: the scatter-gather is consistent with the stated
    business. An individual holding a commercial/charitable registration is not corroborated this way.
    """
    if entity_type == "individual" or not reg_active or screened or unexplained_legs or risk == "high":
        return False
    if ratio is None:
        return False
    if age_days is None or age_days < _ESTABLISHED_REGISTRY_DAYS or ratio < TURNOVER_COVER_RATIO:
        return False
    return not any(str(r.get("risk_category", "")).lower() == "high" for r in recipients)


def assess_registration_corroboration(
    root: str,
    root_kyc: Mapping[str, Any],
    recipients: Sequence[Mapping[str, Any]],
    paths: Sequence[FundFlowPath],
    transactions: Sequence[Mapping[str, Any]],
    registry: Mapping[str, Any],
) -> CorroborationAssessment:
    """Evaluate whether commercial registration is genuinely corroborated or contradicted by flow topology."""
    ref_ts = _reference_timestamp(transactions)
    raw_check = root_kyc.get("registry_check")
    reg_check: Mapping[str, Any] = raw_check if isinstance(raw_check, Mapping) else {}
    reg_active = is_registered(root_kyc)
    age_days = _parse_date_age_days(
        reg_check.get("registered_since") or root_kyc.get("registered_since"), ref_ts
    )
    cp_count, cp_span, regular, recurring_12m = _analyze_counterparty_cadence(registry, transactions, root)

    multi_hop = [p for p in paths if p.hop_count >= 2]
    risk = str(root_kyc.get("risk_category", "")).lower()
    any_sanctions = bool(root_kyc.get("sanctions_flag")) or any(bool(r.get("sanctions_flag")) for r in recipients)
    any_pep = bool(root_kyc.get("pep_flag")) or any(bool(r.get("pep_flag")) for r in recipients)
    ratio = root_turnover_cover_ratio(root, root_kyc, transactions)
    unexplained_legs = find_unexplained_root_legs(root, transactions)
    turnover_ok = _turnover_consistent(
        entity_type=str(root_kyc.get("entity_type", "")).lower(),
        reg_active=reg_active,
        age_days=age_days,
        risk=risk,
        recipients=recipients,
        ratio=ratio,
        unexplained_legs=unexplained_legs,
        screened=any_pep or any_sanctions,
    )
    explained_multihop = turnover_ok or _is_explained_multihop(
        multi_hop,
        recipients,
        reg_active=reg_active,
        age_days=age_days,
        risk=risk,
        recurring_12m=recurring_12m,
        any_pep=any_pep,
        any_sanctions=any_sanctions,
    )
    has_unexplained_multihop = (bool(multi_hop) and not explained_multihop) or bool(unexplained_legs)

    score, reasons = _registry_age_score(reg_active, age_days)
    if turnover_ok:
        score += Decimal("0.15")
        reasons.append(f"declared_turnover_covers_flows_{ratio}x(+0.15)")
    if unexplained_legs:
        reasons.append(f"unexplained_root_leg_{unexplained_legs[0]}(blocks_auto_close)")
    if recurring_12m:
        score += Decimal("0.65")
        reasons.append(f"recurring_12m_cadence_{cp_count}tx_{cp_span}d(+0.65)")
    elif regular:
        score += Decimal("0.35")
        reasons.append(f"regular_counterparty_cadence_{cp_count}tx_{cp_span}d(+0.35)")
    if recipients and not has_unexplained_multihop:
        reg_recip = sum(1 for r in recipients if is_registered(r))
        if reg_recip / len(recipients) >= 0.5:
            score += Decimal("0.15")
            reasons.append(f"verified_recipients_{reg_recip}/{len(recipients)}(+0.15)")
    if explained_multihop and multi_hop:
        reasons.append(f"explained_commercial_multihop_{len(multi_hop)}paths(escrow_or_treasury_cadence)")
    if risk == "high":
        score -= Decimal("0.25")
        reasons.append("high_kyc_risk_penalty(-0.25)")
    if any_pep:
        score -= Decimal("0.30")
        reasons.append("pep_enhanced_due_diligence_required(blocks_auto_close)")
    if any_sanctions:
        score = Decimal("0.00")
        reasons.append("sanctions_watchlist_hit(blocks_auto_close)")
    if has_unexplained_multihop:
        reasons.append(f"unexplained_multihop_scatter_gather_{len(multi_hop)}paths(blocks_auto_close)")

    clamped = max(Decimal("0.00"), min(Decimal("1.00"), score))
    corroborated = (
        (not has_unexplained_multihop)
        and (not any_sanctions)
        and (not any_pep)
        and clamped >= CORROBORATION_THRESHOLD
    )
    return CorroborationAssessment(
        registry_active=reg_active,
        registry_age_days=age_days,
        counterparty_tx_count=cp_count,
        counterparty_span_days=cp_span,
        cadence_regular=regular,
        recurring_payroll_12m=recurring_12m,
        has_unexplained_multihop=has_unexplained_multihop,
        corroboration_score=clamped,
        corroborated_benign=corroborated,
        reasons=tuple(reasons),
        turnover_cover_ratio=ratio,
        unexplained_root_legs=tuple(unexplained_legs),
    )


def _registry_anomalies(profiles: Sequence[Mapping[str, Any]]) -> tuple[list[str], list[str]]:
    stale: list[str] = []
    notes: list[str] = []
    for kyc in profiles:
        acc = str(kyc.get("account_id", "unknown"))
        reg_check = kyc.get("registry_check")
        if not isinstance(reg_check, Mapping) or not reg_check:
            continue
        status = str(reg_check.get("registry_status") or "").upper()
        if status in ("EXPIRED", "REVOKED", "SUSPENDED"):
            stale.append(f"{acc}:{status}")
            notes.append(f"Commercial registry for {acc} is {status} (requires fresh verification)")
        elif bool(kyc.get("is_commercially_registered")) and not bool(reg_check.get("is_registered")):
            stale.append(f"{acc}:CONFLICTING_KYC_VS_REGISTRY")
            notes.append(f"KYC claims commercial registration for {acc} but registry returned {status or 'NOT_FOUND'}")
    return stale, notes


def root_registry_issue(root: str, missing: MissingDataReport) -> bool:
    """The root's own registration is expired, revoked, suspended or contradicts its KYC (entries are `acc:STATUS`)."""
    return any(entry.rsplit(":", 1)[0] == root for entry in missing.stale_or_conflicting_registry)


def registry_gap_is_critical(root: str, missing: MissingDataReport, *, unexplained_layering: bool) -> bool:
    """
    A registry anomaly defers the case to request_info when it concerns the root (its business rationale cannot be
    assessed), or when nothing else in the case is suspicious. An anomaly on a counterparty does not neutralise an
    unexplained multi-hop layering topology: it is reported as missing evidence and the rubric decides.
    """
    if not missing.stale_or_conflicting_registry:
        return False
    return root_registry_issue(root, missing) or not unexplained_layering


def _external_bank_memo_txs(transactions: Sequence[Mapping[str, Any]]) -> list[str]:
    found: list[str] = []
    for t in transactions:
        memo_raw = unwrap_untrusted_data(str(t.get("memo") or t.get("memo_text") or ""))
        tx_id = str(t.get("tx_id") or "")
        if tx_id and _EXTERNAL_BANK_MEMO_RE.search(memo_raw) and tx_id not in found:
            found.append(tx_id)
    return found


def find_pending_documents(profiles: Sequence[Mapping[str, Any]]) -> list[str]:
    """`acc: <pending item>` for every KYC profile whose notes record evidence still outstanding."""
    found: list[str] = []
    for kyc in profiles:
        notes = unwrap_untrusted_data(str(kyc.get("kyc_notes") or ""))
        if m := _PENDING_DOC_RE.search(notes):
            found.append(f"{kyc.get('account_id', 'unknown')}: {m.group(0)}")
    return found


def detect_missing_data(
    root: str,
    network_accounts: Sequence[str],
    transactions: Sequence[Mapping[str, Any]],
    paths: Sequence[FundFlowPath],
    profiles: Sequence[Mapping[str, Any]],
    degraded: Sequence[str],
    corroboration: CorroborationAssessment,
    *,
    at_max_window: bool = False,
) -> MissingDataReport:
    """Explicitly detect missing KYC, stale/conflicting registry, unconsolidated outflows, and external-bank memos."""
    _ = network_accounts
    missing_kyc = list(
        dict.fromkeys(
            m.group(1)
            for note in degraded
            if (m := re.match(r"KYC unavailable for ([A-Za-z0-9\-_]+):", note)) is not None
        )
    )
    stale_or_conflict, reg_notes = _registry_anomalies(profiles)
    ext_tx_ids = _external_bank_memo_txs(transactions)
    pending = find_pending_documents(profiles)
    items: list[str] = []
    if missing_kyc:
        items.append(f"Missing KYC profiles for account(s): {', '.join(missing_kyc)}")
    items.extend(reg_notes)
    items.extend(f"KYC file records outstanding evidence for {entry}" for entry in pending)
    if ext_tx_ids:
        items.append(
            f"External/correspondent bank memo pattern on transaction(s): {', '.join(ext_tx_ids[:4])} "
            "(inter-bank downstream logs required)"
        )

    outbound_targets = {
        str(t["receiver_account"])
        for t in transactions
        if t.get("sender_account") == root and t.get("receiver_account")
    }
    senders_with_downstream = {str(t.get("sender_account")) for t in transactions if t.get("sender_account")}
    unconsolidated = (
        at_max_window
        and len(outbound_targets) >= 2
        and not any(p.hop_count >= 2 for p in paths)
        and not corroboration.corroborated_benign
        and any(acc not in senders_with_downstream for acc in outbound_targets)
    )
    if unconsolidated:
        items.append(
            f"Root {root} dispersed funds to {len(outbound_targets)} counterparties with no downstream "
            "consolidation visible within max scan window"
        )
    pep_accounts = [str(k.get("account_id", "unknown")) for k in profiles if bool(k.get("pep_flag"))]
    any_sanctions_prof = any(bool(k.get("sanctions_flag")) for k in profiles)
    pep_edd_missing = bool(pep_accounts) and not any_sanctions_prof and not any(p.hop_count >= 2 for p in paths)
    if pep_edd_missing:
        items.append(
            f"PEP Enhanced Due Diligence (RBI KYC Para 41) required for {', '.join(pep_accounts)}: "
            "verified Source of Wealth and Senior Management approval missing"
        )

    return MissingDataReport(
        has_explicit_missing_data=bool(
            missing_kyc or stale_or_conflict or ext_tx_ids or unconsolidated or pep_edd_missing or pending
        ),
        missing_kyc_accounts=tuple(missing_kyc),
        stale_or_conflicting_registry=tuple(stale_or_conflict),
        unconsolidated_outflows=unconsolidated,
        pep_edd_missing=pep_edd_missing,
        external_bank_tx_ids=tuple(ext_tx_ids),
        missing_evidence_items=tuple(items),
        pending_documents=tuple(pending),
    )


def corroboration_facts(
    root: str,
    profiles: Sequence[Mapping[str, Any]],
    paths: Sequence[FundFlowPath],
    transactions: Sequence[Mapping[str, Any]],
    registry: Mapping[str, Any],
    degraded: Sequence[str] = (),
) -> dict[str, Any]:
    """Deterministic corroboration and outstanding-evidence facts shown to LLM roles (C2 supervisor, reporter)."""
    root_kyc = next((k for k in profiles if k.get("account_id") == root), profiles[0] if profiles else {})
    recipients = [k for k in profiles if k is not root_kyc]
    corr = assess_registration_corroboration(root, root_kyc, recipients, paths, transactions, registry)
    missing = detect_missing_data(root, [], transactions, paths, list(profiles), degraded, corr)
    ratio = corr.turnover_cover_ratio
    return {
        "root_registry_age_days": corr.registry_age_days,
        "root_turnover_cover_ratio": str(ratio) if ratio is not None else None,
        "corroborated_benign": corr.corroborated_benign,
        "unexplained_multihop": corr.has_unexplained_multihop,
        "unexplained_root_leg_tx_ids": list(corr.unexplained_root_legs),
        "pending_documents": list(missing.pending_documents),
        "reasons": list(corr.reasons),
    }
