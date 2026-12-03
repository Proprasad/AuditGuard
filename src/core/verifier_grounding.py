"""
Prose-number grounding for Verifier v2 (`numbers_match_calc` / `narrative_amounts_grounded`).

Every INR amount and percentage in the worksheet narrative must match a figure the tools produced, within ₹0.01.
Since audit AG2-13 the match is also bound to attribution: when a sentence cites data evidence (`PATH-*`, `TXN-*`,
`KYC-*`, `CALC-*`, `REGISTRY-*`, `CP-*`), its numbers are compared only against those records (plus sums across them
and the alert amount), so "PATH-B moved ₹X" fails when ₹X belongs to PATH-A (`MISATTRIBUTED_AMOUNT` /
`MISATTRIBUTED_PERCENTAGE`). A sentence with no data reference, or whose cited records carry no figure of that kind,
is checked against every figure in the case (paths, registry, `calc_log`), as before.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
import re
from typing import Any

from src.core.canonical import CENT, NumericError, to_money
from src.core.verifier_patterns import DATA_EVIDENCE_PATTERN, as_pct, extract_prose_amounts, extract_prose_percentages

MONEY_TOLERANCE = Decimal("0.01")
_PATH_SERIES = ("total_outflow_inr", "total_consolidated_inr", "net_difference_inr")
# Sentence boundary: terminal punctuation followed by whitespace and a capital/opening mark, or a line break. Digits
# are excluded after the break so "Rs. 5,000" stays in one sentence.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[`\"'])|\n+")

__all__ = ["MONEY_TOLERANCE", "check_prose_numbers", "narrative_fields", "split_sentences"]


@dataclass
class _Known:
    amounts: set[Decimal] = field(default_factory=set)
    pcts: set[Decimal] = field(default_factory=set)


def narrative_fields(ws: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every free-text field of a worksheet that the verifier screens, as `(field_name, text)`."""
    fields: list[tuple[str, str]] = [
        ("recommendation_rationale", str(ws.get("recommendation_rationale", ""))),
        ("analyst_notes", str(ws.get("analyst_notes", "") or "")),
    ]
    fields += [(f"kyc_summaries[{i}]", str(s)) for i, s in enumerate(ws.get("kyc_summaries", []))]
    for i, hyp in enumerate(ws.get("hypotheses", [])):
        if isinstance(hyp, Mapping):
            fields.append((f"hypotheses[{i}].explanation", str(hyp.get("explanation", ""))))
            for key in ("supporting_evidence", "contradicting_evidence"):
                fields += [(f"hypotheses[{i}].{key}", str(e)) for e in hyp.get(key, [])]
    return [(name, text) for name, text in fields if text]


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT.split(text) if s.strip()]


def _as_money(value: Any) -> Decimal | None:
    try:
        return to_money(value)
    except NumericError:
        return None


def _ingest_mapping(
    source: Mapping[str, Any], known: _Known, series: dict[str, list[Decimal]], _depth: int = 0
) -> None:
    for key, value in source.items():
        lk = str(key).lower()
        if isinstance(value, Mapping):
            # Figures a tool returned in a nested block (e.g. `graph_stats.aggregate_root_flow`) are tool output too.
            # They are not added to the cross-record sum series.
            if _depth < 2:
                _ingest_mapping(value, known, {}, _depth + 1)
            continue
        if ("inr" in lk or "amount" in lk) and (m := _as_money(value)) is not None:
            known.amounts.add(m)
            series.setdefault(lk, []).append(m)
        elif ("pct" in lk or "percent" in lk) and (p := as_pct(value)) is not None:
            known.pcts.add(p)
        elif "leakage_ratio" in lk and (lr := as_pct(value)) is not None:
            known.pcts.add((lr * Decimal("100")).quantize(CENT))


def _ingest_path(path: Mapping[str, Any], known: _Known, series: dict[str, list[Decimal]]) -> None:
    for key in _PATH_SERIES:
        if (m := _as_money(path.get(key))) is not None:
            known.amounts.add(m)
            series.setdefault(key, []).append(m)
    if (rp := as_pct(path.get("retention_pct"))) is not None:
        known.pcts.add(rp)
    if (lr := as_pct(path.get("amount_leaked_ratio"))) is not None:
        known.pcts.add((lr * Decimal("100")).quantize(CENT))


def _add_sums(known: _Known, series: Mapping[str, list[Decimal]]) -> None:
    known.amounts.update(sum(vals, Decimal("0.00")) for vals in series.values() if len(vals) > 1)


def _all_case_numbers(
    ws: Mapping[str, Any], registry: Mapping[str, Any], calc_log: Sequence[Mapping[str, Any]]
) -> _Known:
    known = _Known()
    path_series: dict[str, list[Decimal]] = {k: [] for k in _PATH_SERIES}
    for path in ws.get("candidate_paths", []):
        if isinstance(path, Mapping):
            _ingest_path(path, known, path_series)
    known.amounts.update(sum(vals, Decimal("0.00")) for vals in path_series.values() if vals)
    if (alert_amt := _as_money(ws.get("alert_amount_inr"))) is not None:
        known.amounts.add(alert_amt)
    for src in [*registry.values(), *calc_log]:
        if isinstance(src, Mapping):
            _ingest_mapping(src, known, {})
    return known


def _record_for(
    ref: str, ws: Mapping[str, Any], registry: Mapping[str, Any], calc_log: Sequence[Mapping[str, Any]]
) -> tuple[str, Mapping[str, Any]] | None:
    """The one record a cited ID resolves to (registry first), so a path is never counted twice in a sum."""
    if isinstance(rec := registry.get(ref), Mapping):
        return ("path" if ref.startswith("PATH-") else "record"), rec
    for path in ws.get("candidate_paths", []):
        if isinstance(path, Mapping) and str(path.get("path_id", "")) == ref:
            return "path", path
    for entry in calc_log:
        if isinstance(entry, Mapping) and str(entry.get("calc_id", "")) == ref:
            return "record", entry
    return None


def _cited_numbers(
    refs: Collection[str], ws: Mapping[str, Any], registry: Mapping[str, Any], calc_log: Sequence[Mapping[str, Any]]
) -> _Known:
    known: _Known = _Known()
    series: dict[str, list[Decimal]] = {}
    for ref in refs:
        if (found := _record_for(ref, ws, registry, calc_log)) is not None:
            kind, rec = found
            (_ingest_path if kind == "path" else _ingest_mapping)(rec, known, series)
    _add_sums(known, series)
    return known


def _within_cent(val: Decimal | None, known: Collection[Decimal]) -> bool:
    return val is not None and any(abs(val - k) <= MONEY_TOLERANCE for k in known)


@dataclass
class _Tally:
    out: list[Any]
    make: Callable[..., Any]
    errors: int = 0
    total: int = 0

    def check(
        self,
        field_name: str,
        label: str,
        val: Decimal | None,
        case: set[Decimal],
        cited: set[Decimal] | None,
        kind: str,
        refs: list[str],
    ) -> None:
        self.total += 1
        if cited is not None and not _within_cent(val, cited):
            code = f"MISATTRIBUTED_{kind}" if _within_cent(val, case) else f"UNGROUNDED_{kind}"
            detail = f"{label} does not match the evidence cited in the same sentence ({', '.join(refs[:4])})"
        elif cited is None and not _within_cent(val, case):
            code, detail = f"UNGROUNDED_{kind}", f"{label} not in calc_log/outputs"
        else:
            return
        self.out.append(self.make(code=code, field=field_name, detail=detail))
        self.errors += 1


def _data_refs(sentence: str) -> list[str]:
    return list(dict.fromkeys(r.rstrip("-_.") for r in DATA_EVIDENCE_PATTERN.findall(sentence)))


def check_prose_numbers(
    ws: Mapping[str, Any],
    registry: Mapping[str, Any],
    calc_log: Sequence[Mapping[str, Any]],
    out: list[Any],
    make_discrepancy: Callable[..., Any],
) -> tuple[bool, int, int]:
    """Check every prose amount/percentage; returns `(ok, error_count, numbers_checked)` and appends discrepancies."""
    case = _all_case_numbers(ws, registry, calc_log)
    alert_amt = _as_money(ws.get("alert_amount_inr"))
    tally = _Tally(out=out, make=make_discrepancy)
    for name, text in narrative_fields(ws):
        for sentence in split_sentences(text):
            refs = [r for r in _data_refs(sentence) if _record_for(r, ws, registry, calc_log) is not None]
            cited = _cited_numbers(refs, ws, registry, calc_log) if refs else _Known()
            cited_amounts: set[Decimal] | None = None
            if cited.amounts:
                cited_amounts = cited.amounts | ({alert_amt} if alert_amt is not None else set())
            cited_pcts = cited.pcts or None
            for label, amount in extract_prose_amounts(sentence):
                tally.check(name, label, amount, case.amounts, cited_amounts, "AMOUNT", refs)
            for p_label, pct in extract_prose_percentages(sentence):
                tally.check(name, p_label, pct, case.pcts, cited_pcts, "PERCENTAGE", refs)
    return tally.errors == 0, tally.errors, tally.total
