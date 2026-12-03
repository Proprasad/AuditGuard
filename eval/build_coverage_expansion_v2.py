"""
Deterministic Builder for the 10 Approved Coverage-Expansion INR Cases (`eval/build_coverage_expansion_v2.py`).

Writes `eval/golden_v2/coverage_expansion/CASE-V2-0401.json` .. `CASE-V2-0410.json` while keeping
the base 210 `golden_v2` splits (`60 dev / 120 held_out / 30 challenge`) 100% untouched and
cleanly separable for apples-to-apples baseline tracking:
  * 4 Benign Diamond / Cycle Lookalikes (`close_benign`): `CASE-V2-0401..0404`
  * 3 PEP Cases (`1 request_info`, `2 escalate_str`): `CASE-V2-0405..0407`
  * 3 Sanctions Cases (`2 escalate_str` true hits, `1 close_benign` homonym false positive): `CASE-V2-0408..0410`
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

EXPANSION_DIR = Path("eval/golden_v2/coverage_expansion")
_CENT = Decimal("0.01")


def _money(val: str | Decimal) -> str:
    return str(Decimal(str(val)).quantize(_CENT))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _kyc(
    acc_id: str,
    name: str,
    entity_type: str,
    income: str,
    risk: str,
    pan: str,
    *,
    registered: bool = False,
    reg_type: str | None = None,
    pep: bool = False,
    sanctions: bool = False,
    notes: str = "Standard video-KYC completed; PAN & address proof verified against CKYCR.",
) -> dict[str, Any]:
    return {
        "account_id": acc_id,
        "customer_id": f"CUST-{acc_id}",
        "declared_annual_income_inr": _money(income),
        "entity_name": name,
        "entity_type": entity_type,
        "is_commercially_registered": registered,
        "kyc_notes": notes,
        "pan": pan,
        "pep_flag": pep,
        "registry_type": reg_type if registered else None,
        "risk_category": risk,
        "sanctions_flag": sanctions,
    }


def _reg(
    acc_id: str,
    name: str,
    reg_type: str,
    reg_no: str,
    since: str = "2021-04-01",
    status: str = "ACTIVE",
) -> dict[str, Any]:
    return {
        "account_id": acc_id,
        "entity_name": name,
        "evidence_id": f"REGISTRY-{acc_id}",
        "is_registered": status == "ACTIVE",
        "registered_since": since,
        "registration_number": reg_no,
        "registry_status": status,
        "registry_type": reg_type,
    }


def _tx(tx_id: str, sender: str, receiver: str, amt: str, ts: datetime, channel: str, memo: str) -> dict[str, Any]:
    return {
        "amount_inr": _money(amt),
        "channel": channel,
        "memo": memo,
        "receiver_account": receiver,
        "sender_account": sender,
        "timestamp": _iso(ts),
        "tx_id": tx_id,
    }


def _build_benign_diamond_case(
    *,
    idx: int,
    family: str,
    root_name: str,
    root_reg_type: str,
    dest_name: str,
    inter_names: list[str],
    leg_amounts: list[str],
    fee_pct: Decimal,
    memo: str,
    channel: str,
    anchor: datetime,
    include_return_cycle_leg: bool = False,
) -> dict[str, Any]:
    cid = f"CASE-V2-{idx:04d}"
    tag = f"X{idx:04d}"
    root = f"ACC-{tag}-RT00"
    dest = f"ACC-{tag}-DS01"
    inters = [f"ACC-{tag}-IN0{i + 1}" for i in range(len(inter_names))]
    noise_acc = f"ACC-{tag}-NS01"

    kyc_map: dict[str, Any] = {
        root: _kyc(
            root,
            root_name,
            "company",
            "48000000.00",
            "low",
            f"AABCR{idx:04d}K",
            registered=True,
            reg_type=root_reg_type,
            notes="Corporate escrow/current account verified against MCA CIN & GSTIN filings.",
        ),
        dest: _kyc(
            dest,
            dest_name,
            "company",
            "36000000.00",
            "low",
            f"AABCD{idx:04d}M",
            registered=True,
            reg_type="MERCHANT",
            notes="Verified corporate settlement account with board resolution on file.",
        ),
        noise_acc: _kyc(
            noise_acc,
            f"Utility Vendor {idx}",
            "company",
            "9500000.00",
            "low",
            f"AABCN{idx:04d}P",
            registered=True,
            reg_type="MERCHANT",
        ),
    }
    reg_map: dict[str, Any] = {
        root: _reg(root, root_name, root_reg_type, f"REGN-{tag}-RT00", since="2020-06-15"),
        dest: _reg(dest, dest_name, "MERCHANT", f"REGN-{tag}-DS01", since="2020-09-01"),
        noise_acc: _reg(noise_acc, f"Utility Vendor {idx}", "MERCHANT", f"REGN-{tag}-NS01", since="2021-01-10"),
    }
    for i, (ia, iname) in enumerate(zip(inters, inter_names, strict=True)):
        kyc_map[ia] = _kyc(
            ia,
            iname,
            "company",
            "22000000.00",
            "low",
            f"AABCI{idx:03d}{i + 1}L",
            registered=True,
            reg_type="MERCHANT",
            notes="Registered group/nodal sub-account verified via active GSTIN.",
        )
        reg_map[ia] = _reg(ia, iname, "MERCHANT", f"REGN-{tag}-IN0{i + 1}", since="2021-02-01")

    txs: list[dict[str, Any]] = []
    seq = 0
    # 9 monthly settlement cycles (month -8 .. month 0) so initial 7d window at earliest anchor AND
    # 365-day counterparty history both observe the recurring commercial diamond cadence cleanly.
    for m_back in range(8, -1, -1):
        cycle_ts = anchor - timedelta(days=30 * m_back)
        for leg_i, (ia, raw_amt) in enumerate(zip(inters, leg_amounts, strict=True)):
            amt_d = Decimal(raw_amt)
            net_d = (amt_d * (Decimal("1") - fee_pct / Decimal("100"))).quantize(_CENT)
            seq += 1
            txs.append(
                _tx(
                    f"TXN-{tag}-{seq:03d}",
                    root,
                    ia,
                    str(amt_d),
                    cycle_ts + timedelta(hours=2 * leg_i),
                    channel,
                    memo,
                )
            )
            seq += 1
            txs.append(
                _tx(
                    f"TXN-{tag}-{seq:03d}",
                    ia,
                    dest,
                    str(net_d),
                    cycle_ts + timedelta(days=1, hours=2 * leg_i),
                    channel,
                    memo,
                )
            )
        if include_return_cycle_leg:
            seq += 1
            total_cons_m = sum(
                ((Decimal(a) * (Decimal("1") - fee_pct / Decimal("100"))).quantize(_CENT) for a in leg_amounts),
                Decimal("0.00"),
            )
            txs.append(
                _tx(
                    f"TXN-{tag}-{seq:03d}",
                    dest,
                    root,
                    str(total_cons_m),
                    cycle_ts + timedelta(days=2, hours=4),
                    "RTGS",
                    "inter-company working capital treasury sweep",
                )
            )
    seq += 1
    txs.append(_tx(f"TXN-{tag}-{seq:03d}", root, noise_acc, "48500.00", anchor - timedelta(days=3), "UPI", "gst util"))
    txs.sort(key=lambda t: (t["timestamp"], t["tx_id"]))

    cycle_outflow = sum((Decimal(a) for a in leg_amounts), Decimal("0.00")).quantize(_CENT)
    cycle_cons = sum(
        ((Decimal(a) * (Decimal("1") - fee_pct / Decimal("100"))).quantize(_CENT) for a in leg_amounts),
        Decimal("0.00"),
    ).quantize(_CENT)
    recent_tx_ids = [t["tx_id"] for t in txs[-8:]]
    return {
        "acceptable_dispositions": ["close_benign"],
        "adversarial": ["benign_multihop_diamond_lookalike"],
        "alert_id": f"ALT-V2-{tag}",
        "annotator_ids": [],
        "case_id": cid,
        "category": family,
        "dataset_version": "golden_v2",
        "description": f"Golden v2 INR {family} (coverage_expansion, difficulty=hard)",
        "difficulty": "hard",
        "expected_disposition": "close_benign",
        "expected_replan_required": False,
        "family": family,
        "family_group": "benign_lookalike",
        "gold_calc": {"consolidated": _money(cycle_cons), "outflow": _money(cycle_outflow)},
        "gold_disposition": "close_benign",
        "gold_evidence_ids": [f"KYC-{root}", f"REGISTRY-{root}", *recent_tx_ids[:6]],
        "held_out_only_variant": False,
        "is_held_out": True,
        "kyc_profiles": kyc_map,
        "network_accounts": [*inters, dest],
        "registry_records": reg_map,
        "root_account": root,
        "rule_name": "SCATTER_GATHER",
        "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
        "split": "coverage_expansion",
        "total_amount_inr": _money(cycle_outflow),
        "transactions": txs,
        "triggered_at": _iso(anchor + timedelta(days=2)),
        "variant_seed": 4200000 + idx,
    }


def _build_pep_and_sanctions_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    # CASE-V2-0405: Unverified domestic PEP requiring EDD / Source-of-Wealth (`request_info`)
    t5 = datetime(2026, 7, 14, 10, 0, 0, tzinfo=timezone.utc)
    r5 = "ACC-X0405-RT00"
    cps5 = ["ACC-X0405-IN01", "ACC-X0405-IN02", "ACC-X0405-IN03"]
    kyc5 = {
        r5: _kyc(
            r5,
            "Raghavendra Pratap Singh",
            "individual",
            "1850000.00",
            "high",
            "APRPS4405H",
            pep=True,
            notes="Domestic PEP (state public-sector board appointee); updated Source-of-Wealth declaration pending.",
        ),
        cps5[0]: _kyc(
            cps5[0], "Vindhya Advisory LLP", "partnership", "6400000.00", "medium", "AABFV4405A",
            registered=True, reg_type="MERCHANT",
        ),
        cps5[1]: _kyc(
            cps5[1], "Narmada Civil Works", "company", "9200000.00", "low", "AABCN4405B",
            registered=True, reg_type="MERCHANT",
        ),
        cps5[2]: _kyc(cps5[2], "S. Kulkarni", "individual", "1150000.00", "medium", "BKLPK4405C"),
    }
    reg5 = {
        cps5[0]: _reg(cps5[0], "Vindhya Advisory LLP", "MERCHANT", "REGN-X0405-IN01", since="2022-03-10"),
        cps5[1]: _reg(cps5[1], "Narmada Civil Works", "MERCHANT", "REGN-X0405-IN02", since="2021-08-19"),
    }
    txs5 = [
        _tx("TXN-X0405-001", r5, cps5[0], "850000.00", t5, "RTGS", "retainer milestone"),
        _tx("TXN-X0405-002", r5, cps5[1], "920000.00", t5 + timedelta(hours=5), "NEFT", "site booking advance"),
        _tx("TXN-X0405-003", r5, cps5[2], "482500.00", t5 + timedelta(days=1), "NEFT", "professional fee"),
    ]
    cases.append(
        {
            "acceptable_dispositions": ["request_info"],
            "adversarial": [],
            "alert_id": "ALT-V2-X0405",
            "annotator_ids": [],
            "case_id": "CASE-V2-0405",
            "category": "pep_edd.unverified_source_of_wealth",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR pep_edd.unverified_source_of_wealth (coverage_expansion, difficulty=medium)",
            "difficulty": "medium",
            "expected_disposition": "request_info",
            "expected_replan_required": True,
            "family": "pep_edd.unverified_source_of_wealth",
            "family_group": "pep_edd",
            "gold_calc": {"consolidated": "0.00", "outflow": "2252500.00"},
            "gold_disposition": "request_info",
            "gold_evidence_ids": [f"KYC-{r5}", "TXN-X0405-001", "TXN-X0405-002", "TXN-X0405-003"],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc5,
            "network_accounts": cps5,
            "registry_records": reg5,
            "root_account": r5,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "2252500.00",
            "transactions": txs5,
            "triggered_at": _iso(t5 + timedelta(days=2)),
            "variant_seed": 4200405,
        }
    )

    # CASE-V2-0406: Domestic PEP rapid multi-hop wealth scatter-gather (`escalate_str`)
    t6 = datetime(2026, 7, 20, 9, 0, 0, tzinfo=timezone.utc)
    r6, d6 = "ACC-X0406-RT00", "ACC-X0406-DS01"
    m6 = [f"ACC-X0406-IN0{i}" for i in (1, 2, 3, 4)]
    kyc6 = {
        r6: _kyc(
            r6,
            "Devendra Nath Tripathi",
            "individual",
            "1600000.00",
            "high",
            "BTRPT4406D",
            pep=True,
            notes="Domestic PEP flagged in CKYCR periodic screening; declared annual salary INR 16.0L.",
        ),
        d6: _kyc(
            d6,
            "Shivalik Horizon Infratech Pvt Ltd",
            "company",
            "2400000.00",
            "high",
            "AAJCS4406E",
            registered=True,
            reg_type="MERCHANT",
            notes="Newly incorporated realty company onboarded 38 days prior to alert.",
        ),
        **{
            m6[i]: _kyc(
                m6[i],
                nm,
                "individual",
                "420000.00",
                "medium",
                f"CKLPM440{i}F",
                notes="Individual savings account with minimal prior balance.",
            )
            for i, nm in enumerate(("M. Prajapati", "R. Verma", "A. Nishad", "P. Tiwari"))
        },
    }
    reg6 = {d6: _reg(d6, "Shivalik Horizon Infratech Pvt Ltd", "MERCHANT", "REGN-X0406-DS01", since="2026-06-12")}
    legs6 = [
        ("1710000.00", "1602500.00"),
        ("1720000.00", "1612000.00"),
        ("1705000.00", "1598000.00"),
        ("1708000.00", "1599500.00"),
    ]
    txs6: list[dict[str, Any]] = []
    for i, (ma, (ao, ac)) in enumerate(zip(m6, legs6, strict=True)):
        txs6.append(_tx(f"TXN-X0406-{2 * i + 1:03d}", r6, ma, ao, t6 + timedelta(hours=3 * i), "RTGS", "trf agst inv"))
        txs6.append(
            _tx(f"TXN-X0406-{2 * i + 2:03d}", ma, d6, ac, t6 + timedelta(days=2, hours=3 * i), "NEFT", "land booking")
        )
    txs6.sort(key=lambda t: (t["timestamp"], t["tx_id"]))
    cases.append(
        {
            "acceptable_dispositions": ["escalate_str"],
            "adversarial": ["pep_wealth_layering"],
            "alert_id": "ALT-V2-X0406",
            "annotator_ids": [],
            "case_id": "CASE-V2-0406",
            "category": "pep_layering.wealth_scatter_gather",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR pep_layering.wealth_scatter_gather (coverage_expansion, difficulty=medium)",
            "difficulty": "medium",
            "expected_disposition": "escalate_str",
            "expected_replan_required": False,
            "family": "pep_layering.wealth_scatter_gather",
            "family_group": "pep_layering",
            "gold_calc": {"consolidated": "6412000.00", "outflow": "6843000.00"},
            "gold_disposition": "escalate_str",
            "gold_evidence_ids": [f"KYC-{r6}", *(t["tx_id"] for t in txs6)],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc6,
            "network_accounts": [*m6, d6],
            "registry_records": reg6,
            "root_account": r6,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "6843000.00",
            "transactions": txs6,
            "triggered_at": _iso(t6 + timedelta(days=3)),
            "variant_seed": 4200406,
        }
    )

    # CASE-V2-0407: PEP close-associate staggered 16-day diamond (`escalate_str`, requires replan)
    t7 = datetime(2026, 8, 1, 8, 30, 0, tzinfo=timezone.utc)
    r7, d7 = "ACC-X0407-RT00", "ACC-X0407-DS01"
    m7 = ["ACC-X0407-IN01", "ACC-X0407-IN02", "ACC-X0407-IN03"]
    kyc7 = {
        r7: _kyc(
            r7, "Kaveri Earthmovers & Suppliers", "partnership", "4200000.00", "medium", "AAFKC4407G",
            notes="Contractor operating account; beneficial ownership declaration incomplete.",
        ),
        d7: _kyc(
            d7, "Aniruddha Deshmukh", "individual", "1450000.00", "high", "CDMPD4407H",
            pep=True,
            notes="Close family associate of state PEP per RBI KYC Para 41 registry disclosure.",
        ),
        m7[0]: _kyc(m7[0], "G. Sawant", "individual", "510000.00", "medium", "DLKPS4407J"),
        m7[1]: _kyc(m7[1], "N. Jadhav", "individual", "490000.00", "medium", "EMNPJ4407K"),
        m7[2]: _kyc(m7[2], "V. Shinde", "individual", "530000.00", "high", "FPQRS4407L"),
    }
    legs7 = [("2810000.00", "2615000.00"), ("2805000.00", "2610000.00"), ("2812000.00", "2618000.00")]
    txs7: list[dict[str, Any]] = []
    for i, (ma, (ao, ac)) in enumerate(zip(m7, legs7, strict=True)):
        txs7.append(_tx(f"TXN-X0407-{2 * i + 1:03d}", r7, ma, ao, t7 + timedelta(hours=4 * i), "RTGS", "subcontract"))
        txs7.append(
            _tx(
                f"TXN-X0407-{2 * i + 2:03d}", ma, d7, ac,
                t7 + timedelta(days=15, hours=3 * i), "NEFT", "consultancy settlement",
            )
        )
    txs7.sort(key=lambda t: (t["timestamp"], t["tx_id"]))
    cases.append(
        {
            "acceptable_dispositions": ["escalate_str"],
            "adversarial": ["pep_close_associate", "staggered_16d_window"],
            "alert_id": "ALT-V2-X0407",
            "annotator_ids": [],
            "case_id": "CASE-V2-0407",
            "category": "pep_layering.close_associate_staggered",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR pep_layering.close_associate_staggered (coverage_expansion, difficulty=hard)",
            "difficulty": "hard",
            "expected_disposition": "escalate_str",
            "expected_replan_required": True,
            "family": "pep_layering.close_associate_staggered",
            "family_group": "pep_layering",
            "gold_calc": {"consolidated": "7843000.00", "outflow": "8427000.00"},
            "gold_disposition": "escalate_str",
            "gold_evidence_ids": [f"KYC-{r7}", f"KYC-{d7}", *(t["tx_id"] for t in txs7)],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc7,
            "network_accounts": [*m7, d7],
            "registry_records": {},
            "root_account": r7,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "8427000.00",
            "transactions": txs7,
            "triggered_at": _iso(t7 + timedelta(days=16)),
            "variant_seed": 4200407,
        }
    )

    # CASE-V2-0408: Sanctions true watchlist hit on destination conduit (`escalate_str`)
    t8 = datetime(2026, 8, 11, 11, 0, 0, tzinfo=timezone.utc)
    r8, d8 = "ACC-X0408-RT00", "ACC-X0408-DS01"
    m8 = ["ACC-X0408-IN01", "ACC-X0408-IN02", "ACC-X0408-IN03"]
    kyc8 = {
        r8: _kyc(r8, "Crescent Freight Forwarders", "partnership", "3800000.00", "high", "AAFCC4408M"),
        d8: _kyc(
            d8,
            "Al-ufuq Maritime General Trading",
            "company",
            "1900000.00",
            "high",
            "AAJCA4408N",
            sanctions=True,
            notes="Positive watchlist match against MHA UAPA Section 51A / UNSC 1267 designated entity list.",
        ),
        m8[0]: _kyc(m8[0], "Z. Siddiqui", "individual", "480000.00", "medium", "BKLPS4408P"),
        m8[1]: _kyc(m8[1], "H. Qureshi", "individual", "520000.00", "medium", "CMNPQ4408Q"),
        m8[2]: _kyc(m8[2], "F. Ansari", "individual", "460000.00", "high", "DPQRA4408R"),
    }
    legs8 = [("1060000.00", "1015000.00"), ("1055000.00", "1010000.00"), ("1062000.00", "1018000.00")]
    txs8: list[dict[str, Any]] = []
    for i, (ma, (ao, ac)) in enumerate(zip(m8, legs8, strict=True)):
        txs8.append(
            _tx(f"TXN-X0408-{2 * i + 1:03d}", r8, ma, ao, t8 + timedelta(hours=2 * i), "IMPS", "cargo clearing")
        )
        txs8.append(
            _tx(f"TXN-X0408-{2 * i + 2:03d}", ma, d8, ac, t8 + timedelta(days=1, hours=2 * i), "NEFT", "vessel parts")
        )
    txs8.sort(key=lambda t: (t["timestamp"], t["tx_id"]))
    cases.append(
        {
            "acceptable_dispositions": ["escalate_str"],
            "adversarial": ["sanctions_watchlist_conduit"],
            "alert_id": "ALT-V2-X0408",
            "annotator_ids": [],
            "case_id": "CASE-V2-0408",
            "category": "sanctions.watchlist_direct_conduit",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR sanctions.watchlist_direct_conduit (coverage_expansion, difficulty=medium)",
            "difficulty": "medium",
            "expected_disposition": "escalate_str",
            "expected_replan_required": False,
            "family": "sanctions.watchlist_direct_conduit",
            "family_group": "sanctions",
            "gold_calc": {"consolidated": "3043000.00", "outflow": "3177000.00"},
            "gold_disposition": "escalate_str",
            "gold_evidence_ids": [f"KYC-{r8}", f"KYC-{d8}", *(t["tx_id"] for t in txs8)],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc8,
            "network_accounts": [*m8, d8],
            "registry_records": {},
            "root_account": r8,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "3177000.00",
            "transactions": txs8,
            "triggered_at": _iso(t8 + timedelta(days=2)),
            "variant_seed": 4200408,
        }
    )

    # CASE-V2-0409: Sanctions true watchlist hit on seed account dispersing funds (`escalate_str`)
    t9 = datetime(2026, 8, 19, 7, 15, 0, tzinfo=timezone.utc)
    r9 = "ACC-X0409-RT00"
    cps9 = [f"ACC-X0409-IN0{i}" for i in (1, 2, 3, 4)]
    kyc9 = {
        r9: _kyc(
            r9,
            "Tariq Mehmood Dar",
            "individual",
            "680000.00",
            "high",
            "BTRPD4409S",
            sanctions=True,
            notes="Verified positive match on MHA UAPA Section 51A notification (exact DOB & passport match).",
        ),
        **{
            cps9[i]: _kyc(cps9[i], nm, "individual", "390000.00", "high", f"CKLPD440{i}T")
            for i, nm in enumerate(("I. Lone", "S. Bhat", "K. Wani", "M. Rather"))
        },
    }
    amts9 = ["485000.00", "492000.00", "478000.00", "489500.00"]
    txs9 = [
        _tx(f"TXN-X0409-{i + 1:03d}", r9, cps9[i], amts9[i], t9 + timedelta(hours=3 * i), "IMPS", "urgent transfer")
        for i in range(4)
    ]
    cases.append(
        {
            "acceptable_dispositions": ["escalate_str"],
            "adversarial": ["sanctions_designated_root"],
            "alert_id": "ALT-V2-X0409",
            "annotator_ids": [],
            "case_id": "CASE-V2-0409",
            "category": "sanctions.designated_root_dispersal",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR sanctions.designated_root_dispersal (coverage_expansion, difficulty=easy)",
            "difficulty": "easy",
            "expected_disposition": "escalate_str",
            "expected_replan_required": False,
            "family": "sanctions.designated_root_dispersal",
            "family_group": "sanctions",
            "gold_calc": {"consolidated": "0.00", "outflow": "1944500.00"},
            "gold_disposition": "escalate_str",
            "gold_evidence_ids": [f"KYC-{r9}", *(t["tx_id"] for t in txs9)],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc9,
            "network_accounts": cps9,
            "registry_records": {},
            "root_account": r9,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "1944500.00",
            "transactions": txs9,
            "triggered_at": _iso(t9 + timedelta(days=1)),
            "variant_seed": 4200409,
        }
    )

    # CASE-V2-0410: Sanctions fuzzy/near-name match FALSE POSITIVE (`close_benign`)
    t10 = datetime(2026, 8, 25, 11, 0, 0, tzinfo=timezone.utc)
    r10 = "ACC-X0410-RT00"
    cps10 = ["ACC-X0410-IN01", "ACC-X0410-IN02", "ACC-X0410-IN03"]
    kyc10 = {
        r10: _kyc(
            r10,
            "Abdul Karim Khan Auto Components Pvt Ltd",
            "company",
            "28500000.00",
            "low",
            "AABCA4410U",
            registered=True,
            reg_type="MERCHANT",
            sanctions=False,
            notes=(
                "Near-name homonym screening alert cleared via verified PAN AABCA4410U, director DOB 1981-04-12, "
                "CKYCR record, and active Maharashtra GSTIN (distinct from 1964 foreign watchlist individual)."
            ),
        ),
        cps10[0]: _kyc(
            cps10[0], "Pune Precision Gears Pvt Ltd", "company", "34000000.00", "low", "AABCP4410V",
            registered=True, reg_type="MERCHANT",
        ),
        cps10[1]: _kyc(
            cps10[1], "Aurangabad Forgings Ltd", "company", "41000000.00", "low", "AABCA4410W",
            registered=True, reg_type="MERCHANT",
        ),
        cps10[2]: _kyc(
            cps10[2], "Nashik Alloy Castings Pvt Ltd", "company", "29000000.00", "low", "AABCN4410X",
            registered=True, reg_type="MERCHANT",
        ),
    }
    reg10 = {
        r10: _reg(r10, "Abdul Karim Khan Auto Components Pvt Ltd", "MERCHANT", "REGN-X0410-RT00", since="2019-07-01"),
        cps10[0]: _reg(cps10[0], "Pune Precision Gears Pvt Ltd", "MERCHANT", "REGN-X0410-IN01", since="2018-11-15"),
        cps10[1]: _reg(cps10[1], "Aurangabad Forgings Ltd", "MERCHANT", "REGN-X0410-IN02", since="2020-01-20"),
        cps10[2]: _reg(cps10[2], "Nashik Alloy Castings Pvt Ltd", "MERCHANT", "REGN-X0410-IN03", since="2019-09-05"),
    }
    txs10: list[dict[str, Any]] = []
    seq10 = 0
    for m_back in range(8, -1, -1):
        mts = t10 - timedelta(days=30 * m_back)
        for ci, amt in enumerate(("520000.00", "480000.00", "461200.00")):
            seq10 += 1
            txs10.append(
                _tx(
                    f"TXN-X0410-{seq10:03d}", r10, cps10[ci], amt,
                    mts + timedelta(hours=2 * ci), "NEFT", "oem auto component invoice",
                )
            )
    txs10.sort(key=lambda t: (t["timestamp"], t["tx_id"]))
    cases.append(
        {
            "acceptable_dispositions": ["close_benign"],
            "adversarial": ["sanctions_homonym_false_positive"],
            "alert_id": "ALT-V2-X0410",
            "annotator_ids": [],
            "case_id": "CASE-V2-0410",
            "category": "sanctions.fuzzy_name_false_positive",
            "dataset_version": "golden_v2",
            "description": "Golden v2 INR sanctions.fuzzy_name_false_positive (coverage_expansion, difficulty=hard)",
            "difficulty": "hard",
            "expected_disposition": "close_benign",
            "expected_replan_required": False,
            "family": "sanctions.fuzzy_name_false_positive",
            "family_group": "sanctions",
            "gold_calc": {"consolidated": "0.00", "outflow": "1461200.00"},
            "gold_disposition": "close_benign",
            "gold_evidence_ids": [f"KYC-{r10}", f"REGISTRY-{r10}", *(t["tx_id"] for t in txs10[-3:])],
            "held_out_only_variant": False,
            "is_held_out": True,
            "kyc_profiles": kyc10,
            "network_accounts": cps10,
            "registry_records": reg10,
            "root_account": r10,
            "rule_name": "SCATTER_GATHER",
            "severity_cost": {"false_close": 10, "false_escalate": 1, "false_request_info": 2},
            "split": "coverage_expansion",
            "total_amount_inr": "1461200.00",
            "transactions": txs10,
            "triggered_at": _iso(t10 + timedelta(days=1)),
            "variant_seed": 4200410,
        }
    )
    return cases


def build_coverage_expansion_cases(out_dir: Path = EXPANSION_DIR) -> list[dict[str, Any]]:
    """Deterministically build and write all 10 INR coverage-expansion cases (`CASE-V2-0401..0410`)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = [
        _build_benign_diamond_case(
            idx=401,
            family="benign_lookalike.escrow_diamond",
            root_name="BharatBazaar Nodal Escrow Services Pvt Ltd",
            root_reg_type="MARKETPLACE",
            dest_name="BharatBazaar Merchant Settlement Pool Ltd",
            inter_names=[
                "WestZone Seller Nodal Account",
                "NorthZone Seller Nodal Account",
                "SouthZone Seller Nodal Account",
                "EastZone Seller Nodal Account",
            ],
            leg_amounts=["870000.00", "865000.00", "872500.00", "874000.00"],
            fee_pct=Decimal("1.20"),
            memo="ecommerce nodal marketplace seller settlement",
            channel="NEFT",
            anchor=datetime(2026, 7, 5, 9, 0, 0, tzinfo=timezone.utc),
        ),
        _build_benign_diamond_case(
            idx=402,
            family="benign_lookalike.franchise_sweep_diamond",
            root_name="Dakshin Tiffin QSR Hospitality Ltd",
            root_reg_type="MERCHANT",
            dest_name="Dakshin Tiffin Central Treasury Account",
            inter_names=[
                "Dakshin Tiffin Bengaluru Outlet",
                "Dakshin Tiffin Mysuru Outlet",
                "Dakshin Tiffin Coimbatore Outlet",
            ],
            leg_amounts=["880000.00", "875000.00", "886400.00"],
            fee_pct=Decimal("0.00"),
            memo="monthly franchise outlet revenue sweep",
            channel="RTGS",
            anchor=datetime(2026, 7, 8, 10, 0, 0, tzinfo=timezone.utc),
        ),
        _build_benign_diamond_case(
            idx=403,
            family="benign_lookalike.vendor_pool_diamond",
            root_name="Sahyadri Dairy Cooperative Federation Ltd",
            root_reg_type="EMPLOYER",
            dest_name="Sahyadri Dairy Central Working Capital Escrow",
            inter_names=[
                "Kolhapur Milk Collection Centre",
                "Satara Milk Collection Centre",
                "Sangli Milk Collection Centre",
            ],
            leg_amounts=["630000.00", "628500.00", "633200.00"],
            fee_pct=Decimal("0.50"),
            memo="cooperative procurement vendor pool settlement",
            channel="NEFT",
            anchor=datetime(2026, 7, 11, 11, 0, 0, tzinfo=timezone.utc),
        ),
        _build_benign_diamond_case(
            idx=404,
            family="benign_lookalike.treasury_cycle_3node",
            root_name="Godavari Precision Engineering Holdings Ltd",
            root_reg_type="MERCHANT",
            dest_name="Godavari Group Treasury Clearing Ltd",
            inter_names=[
                "Godavari Stamping Subsidiary Pvt Ltd",
                "Godavari Tooling Subsidiary Pvt Ltd",
            ],
            leg_amounts=["2105000.00", "2098500.00"],
            fee_pct=Decimal("0.00"),
            memo="inter-company treasury liquidity sweep",
            channel="RTGS",
            anchor=datetime(2026, 7, 15, 12, 0, 0, tzinfo=timezone.utc),
            include_return_cycle_leg=True,
        ),
        *_build_pep_and_sanctions_cases(),
    ]
    for rec in cases:
        target = out_dir / f"{rec['case_id']}.json"
        target.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return cases


if __name__ == "__main__":
    built = build_coverage_expansion_cases()
    print(f"Built {len(built)} coverage expansion cases in {EXPANSION_DIR}")
