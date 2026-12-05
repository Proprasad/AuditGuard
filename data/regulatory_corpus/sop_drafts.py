"""
DRAFT internal SOP passages (corpus review, 2026-12-05). NOT part of the corpus until the reviewer approves them.

The corpus review pack found AuditGuard guidance credited to RBI or FIU-IND. Where no existing SOP carries that
guidance, these drafts restate it as AuditGuard's own procedure: no regulator attribution, and none of the
synthetic-data numbers (fee bands, day ranges, hop counts) of the FIU-IND indicators. Each draft keeps the category of
the passage it replaces, so the verifier's citation-relevance check (category based) still accepts it, and reuses its
vocabulary, so the same searches still find it.

To adopt: review the text, add `*DRAFT_SOPS` to `build_fiu_and_sop_passages()` in `corpus_fiu_sop.py`, rebuild, then
record each rejection with `--replaced-by` (see `REPLACES` and `docs/audit/SOP_DRAFTS.md`).
"""

from __future__ import annotations

from typing import Any

from data.regulatory_corpus.corpus_fiu_sop import _sop

DRAFT_SOPS: list[dict[str, Any]] = [
    _sop(
        "SOP-SG-011",
        "AuditGuard Internal AML SOP — Wholesale & Trade Settlement Look-Alikes",
        "wholesale-trade-settlements",
        "commercial_verification",
        """AuditGuard Internal SOP-SG-011 covers wholesale and trade settlement patterns that resemble
        scatter-gather layering. Distributors, agricultural mandi traders and B2B wholesalers routinely receive
        pooled buyer payments into a commercial current account and remit funds onward to multiple suppliers,
        which produces a fan-in and fan-out graph. To treat such a flow as lawful trade, investigators must
        corroborate active GSTIN registration with filing continuity, a valid MCA or proprietorship
        registration, multi-month recurring buyer-supplier counterparty history from `get_counterparty_history`,
        a retained working-capital margin consistent with trading rather than unexplained fee retention, and
        alignment between payment ticket sizes and the declared business turnover in the customer's KYC
        profile. Where registration is active but counterparty history is absent, or retention is consistent
        across unrelated personal accounts, investigators recommend `request_info` or escalation rather than
        `close_benign`. This SOP is AuditGuard investigative guidance, not regulatory text.""",
    ),
    _sop(
        "SOP-SG-016",
        "AuditGuard Internal AML SOP — Corroborating Commercial Settlements",
        "corroborating-commercial-settlements",
        "commercial_verification",
        """AuditGuard Internal SOP-SG-016 sets out how investigators decide whether a high-value
        multi-counterparty fund flow represents legitimate commercial operations. They corroborate documentary
        registration status, such as an active GSTIN, MCA CIN or Section 80G approval, alongside behavioural
        evidence: historical counterparty relationships, a recurring settlement cadence, and alignment between
        transaction amounts and declared business turnover. A single registry flag without corroborating
        counterparty history or a consistent commercial cadence does not suffice to close a scatter-gather alert
        that shows unexplained intermediate hops or fee retention. Corroborating a benign commercial hypothesis
        therefore requires independent confirmation of active statutory registration paired with recurring
        multi-month counterparty settlement history and payment ticket sizes that match the declared turnover.
        When these signals agree, investigators may recommend `close_benign` for human review. This SOP is
        AuditGuard investigative guidance, not regulatory text.""",
    ),
    _sop(
        "SOP-SG-012",
        "AuditGuard Internal AML SOP — Charitable Relief Pools vs Layering",
        "ngo-relief-pools",
        "ngo_monitoring",
        """AuditGuard Internal SOP-SG-012 covers charitable relief collections and disaster-aid disbursements,
        which naturally show fan-in pooling followed by fan-out distribution and so resemble scatter-gather
        layering. Investigators distinguish legitimate charitable operations from misuse of a trust or
        non-profit organisation by checking four signals together: active NITI Aayog DARPAN registration and
        Section 80G or 12A status from `check_commercial_registry`; donor inflows that match a public
        fundraising campaign; disbursements to verified relief vendors or enrolled beneficiaries without
        unexplained intermediary commission retention; and no circular reconsolidation back into
        trustee-controlled or other private accounts. Trustee and beneficial-owner details in the KYC profile
        are reviewed as part of the same check. Statutory reporting obligations for receipts by non-profit
        organisations are set out in the PML Rules passages and are not restated here. A registration flag on
        its own never closes an alert. This SOP is AuditGuard investigative guidance, not regulatory text.""",
    ),
    _sop(
        "SOP-SG-013",
        "AuditGuard Internal AML SOP — Risk Tier Is Not a Disposition",
        "risk-tier-not-disposition",
        "risk_categorization",
        """AuditGuard Internal SOP-SG-013 separates customer risk categorisation from the disposition of an
        alert. A High risk category, for example a bullion dealer, import-export firm or cash-intensive
        business, calls for closer scrutiny and enhanced due diligence but does not by itself make a transfer
        suspicious. Conversely, a Low risk salaried account taken over as a mule conduit can carry serious
        layering. Investigators therefore never decide a disposition from the KYC risk tier alone. They weigh
        the tier together with the reconstructed fund-flow paths, exact conservation and retention figures,
        counterparty cadence and commercial corroboration, and they record in the worksheet which of these
        signals supports each hypothesis. Risk tier guides how intensively an account is monitored and how
        often its KYC is refreshed; the refresh intervals themselves are regulatory and are cited from the
        periodic-updation passages, not from this SOP. This SOP is AuditGuard investigative guidance, not
        regulatory text.""",
    ),
    _sop(
        "SOP-SG-014",
        "AuditGuard Internal AML SOP — Sanctions Near-Name Hit Disambiguation",
        "sanctions-near-name",
        "sanctions",
        """AuditGuard Internal SOP-SG-014 covers fuzzy or phonetic near-name sanctions and watchlist hits,
        which are frequent in large Indian customer bases where common surnames and trade names overlap with
        designated persons. Before escalating an alert solely on a name-similarity hit, investigators
        disambiguate the identity against secondary identifiers on file: verified PAN, date of birth,
        parentage, CKYCR identifier, passport or other officially valid document number, and active GSTIN or
        MCA registration. A hit is treated as a false positive only when these identifiers conclusively rule
        out the designated person and the KYC profile records the screening clearance. Even then the
        clearance and its evidence are documented in the worksheet, and any closure remains a recommendation
        for human reviewer sign-off; the system never clears a sanctions hit on its own. Where identifiers are
        missing or conflict, investigators recommend `request_info`. This SOP is AuditGuard investigative
        guidance, not regulatory text.""",
    ),
    _sop(
        "SOP-SG-015",
        "AuditGuard Internal AML SOP — Intermediary Retention (Fee-Skimming) Check",
        "intermediary-retention",
        "fee_skimming",
        """AuditGuard Internal SOP-SG-015 covers intermediary accounts that keep a share of incoming funds
        before forwarding the rest to a common consolidation beneficiary, a pattern consistent with
        compensated money-mule layering. Strict zero-leakage conservation checks miss such chains, so when
        `find_candidate_fund_flows` reports retention on a path, or flags fee skimming against the platform's
        configured threshold, investigators compute the exact net difference and retention percentage with
        `calc` and quote only those figures. They then check whether each retaining intermediary holds a GSTIN
        or MCA business registration and whether its counterparty history corroborates bona fide brokerage or
        commission arrangements. Consistent retention across unrelated personal accounts that lack commercial
        registration or invoicing supports the suspicious hypothesis; documented brokerage with recurring
        history supports the benign one. Retention figures are never estimated mentally or rounded. This SOP
        is AuditGuard investigative guidance, not regulatory text.""",
    ),
]

# Rejected passage -> the SOP that carries its guidance (record each with `corpus decide --replaced-by`).
REPLACES: dict[str, str] = {
    # P35-P04 first mapped to SOP-SG-009, which covers the same idea in other words; a dev check showed C0's search
    # then found no commercial-verification passage on 3 benign cases, so its wording moved to SOP-SG-016 instead.
    "RBI-KYC-2016-P35-P04": "SOP-SG-016",
    "RBI-KYC-2016-P16-P03": "SOP-SG-004",  # existing: corporate payroll verification
    "RBI-KYC-2016-P16-P04": "SOP-SG-005",  # existing: wedding and social event payouts
    "FIU-IND-RFI-BA-02": "SOP-SG-001",  # existing: bounded replanning (widen the time window)
    "FIU-IND-RFI-BA-05": "SOP-SG-001",  # existing: bounded replanning (deeper hops)
    "RBI-KYC-2016-P35-P06": "SOP-SG-011",
    "RBI-KYC-2016-P56-P02": "SOP-SG-012",
    "RBI-KYC-2016-P38-P03": "SOP-SG-013",
    "RBI-KYC-2016-P51-P02": "SOP-SG-014",
    "FIU-IND-RFI-BA-04": "SOP-SG-015",
}
