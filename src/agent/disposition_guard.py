"""
Deterministic disposition guard applied to every LLM `finish` (C1 and the C2 reporter_critic), 2026-12-01.

When a fetched KYC profile records evidence still outstanding (a correspondent bank statement, a KYC refresh), the
file is known to be incomplete, so neither an STR escalation nor a benign closure can rest on it yet: the worksheet is
deferred to `request_info`. C0 and the rule engine already decide this way (`find_pending_documents` /
`_has_critical_gap`); a local 9B model ignored the same rule when it was only stated in its prompt.

A sanctions hit is decisive (as in the rule engine): escalate/close/`request_info` recommendations are forced to
`escalate_str`. PEP-EDD gaps, external-bank memos, a missing root KYC fetch, and a critical root registry gap defer
to `request_info`. The override is never silent: the rationale says what the model recommended and why it was
changed, and the outstanding item is added to `missing_evidence`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.core.corroboration import (
    assess_registration_corroboration,
    detect_missing_data,
    find_pending_documents,
    registry_gap_is_critical,
)
from src.models import DispositionDecision, FundFlowPath

GUARD_PREFIX = "Disposition guard:"


@dataclass(frozen=True)
class GuardResult:
    disposition: DispositionDecision
    rationale: str
    missing_evidence: list[str]
    applied: bool


def _override(
    model_disp: DispositionDecision,
    rationale: str,
    missing_evidence: Sequence[str],
    forced: DispositionDecision,
    reason: str,
    extra_missing: Sequence[str] = (),
) -> GuardResult:
    """Force `forced` when the model chose something else; always append new missing-evidence items."""
    extras = [e for e in extra_missing if e not in missing_evidence]
    if model_disp == forced:
        return GuardResult(model_disp, rationale, [*missing_evidence, *extras], applied=False)
    note = (
        f"{GUARD_PREFIX} {reason}. The model recommended {model_disp.value}; "
        f"the case is set to {forced.value}."
    )
    return GuardResult(forced, f"{rationale} {note}", [*missing_evidence, *extras], applied=True)


def apply_pending_evidence_guard(
    disposition: DispositionDecision,
    rationale: str,
    missing_evidence: Sequence[str],
    profiles: Sequence[Mapping[str, Any]],
    evidence_registry: Mapping[str, Any],
    *,
    root_account: str = "",
    transactions: Sequence[Mapping[str, Any]] = (),
    paths: Sequence[FundFlowPath] = (),
    degraded: Sequence[str] = (),
) -> GuardResult:
    """
    Align an LLM finish with the rule-engine / C0 screening rules.

    Order: sanctions (escalate) beat every deferral; then missing root KYC, PEP-EDD, pending documents,
    external-bank memos, and a critical root registry gap defer to `request_info`.
    """
    unchanged = GuardResult(disposition, rationale, list(missing_evidence), applied=False)
    profile_list = list(profiles)
    path_list = list(paths)
    tx_list = list(transactions)
    root = root_account or next(
        (str(k.get("account_id", "")) for k in profile_list if k.get("account_id")),
        "",
    )

    any_sanctions = any(bool(k.get("sanctions_flag")) for k in profile_list)
    if any_sanctions:
        flagged = [str(k.get("account_id", "unknown")) for k in profile_list if bool(k.get("sanctions_flag"))]
        return _override(
            disposition,
            rationale,
            missing_evidence,
            DispositionDecision.ESCALATE_STR,
            f"positive sanctions watchlist flag on account(s) {', '.join(flagged)}",
        )

    # No KYC fetched for the root: the model cannot close or escalate on an empty file.
    if root and not any(str(k.get("account_id", "")) == root for k in profile_list):
        return _override(
            disposition,
            rationale,
            missing_evidence,
            DispositionDecision.REQUEST_INFO,
            "root KYC was not fetched before finish",
            [f"Missing KYC profile for root account {root}"],
        )

    root_kyc = next(
        (k for k in profile_list if k.get("account_id") == root),
        profile_list[0] if profile_list else {},
    )
    recipients = [k for k in profile_list if k is not root_kyc]
    corr = assess_registration_corroboration(root, root_kyc, recipients, path_list, tx_list, evidence_registry)
    missing = detect_missing_data(root, [], tx_list, path_list, profile_list, degraded, corr)

    if missing.pep_edd_missing:
        pep_accounts = [str(k.get("account_id", "unknown")) for k in profile_list if bool(k.get("pep_flag"))]
        item = (
            f"PEP Enhanced Due Diligence (RBI KYC Para 41) required for {', '.join(pep_accounts)}: "
            "verified Source of Wealth and Senior Management approval missing"
        )
        return _override(
            disposition,
            rationale,
            missing_evidence,
            DispositionDecision.REQUEST_INFO,
            f"PEP flag without multi-hop EDD path for {', '.join(pep_accounts)}",
            [item],
        )

    pending = find_pending_documents(profile_list)
    if pending:
        items: list[str] = []
        for entry in pending:
            acc, _, what = entry.partition(": ")
            kyc_id = f"KYC-{acc}"
            items.append(f"{what} ({kyc_id})" if kyc_id in evidence_registry else what)
        listed = "; ".join(items)
        extras = [f"Outstanding evidence recorded in the KYC file: {item}" for item in items]
        if disposition == DispositionDecision.REQUEST_INFO:
            new_missing = [*missing_evidence, *[e for e in extras if e not in missing_evidence]]
            return GuardResult(disposition, rationale, new_missing, applied=False)
        note = (
            f"{GUARD_PREFIX} the KYC file records outstanding evidence ({listed}). The model recommended "
            f"{disposition.value}; the case is deferred to request_info until that evidence is received."
        )
        return GuardResult(
            DispositionDecision.REQUEST_INFO,
            f"{rationale} {note}",
            [*missing_evidence, *[e for e in extras if e not in missing_evidence]],
            applied=True,
        )

    if missing.external_bank_tx_ids:
        listed = ", ".join(missing.external_bank_tx_ids[:4])
        item = (
            f"External/correspondent bank memo pattern on transaction(s): {listed} "
            "(inter-bank downstream logs required)"
        )
        return _override(
            disposition,
            rationale,
            missing_evidence,
            DispositionDecision.REQUEST_INFO,
            f"external/correspondent bank memo on transaction(s) {listed}",
            [item],
        )

    multi_hop = any(p.hop_count >= 2 for p in path_list)
    unexplained = multi_hop and corr.has_unexplained_multihop
    if registry_gap_is_critical(root, missing, unexplained_layering=unexplained):
        items = list(missing.missing_evidence_items) or [
            "Root commercial registration is stale or conflicts with KYC"
        ]
        return _override(
            disposition,
            rationale,
            missing_evidence,
            DispositionDecision.REQUEST_INFO,
            "critical commercial-registry gap on the root account",
            items[:2],
        )

    return unchanged
