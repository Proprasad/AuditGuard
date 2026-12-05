"""
Deterministic mappings used by the disposition report (tables in docs/audit/DISPOSITION_REPORT_PLAN.md).

* `normalise_disposition`: internal and legacy uppercase disposition values -> one internal value.
* `report_outcome`: internal value -> (code, outcome text) shown on the report.
* `alert_category`: alert rule -> configured category and typology (`config/models.yaml -> reporting`).
* `screen_text`: the existing tipping-off and prohibited-claims checks, run over every free-text block rendered.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Literal, Optional

from src.config import get_policy
from src.core.reporting_policy import AlertCategory
from src.core.verifier_patterns import check_prohibited_claims, check_tipping_off

logger = logging.getLogger("auditguard.reporting")

_LEGACY = {
    "ESCALATE_STR_REVIEW": "escalate_str",
    "CLOSE_BENIGN": "close_benign",
    "INSUFFICIENT_DATA": "request_info",
    "REJECTED": "rejected",
    "PENDING": "pending",
}
OUTCOMES: dict[str, str] = {
    "escalate_str": "Escalated - STR review",
    "close_benign": "Closed - no suspicion",
    "request_info": "Resolved - pending information (RFI)",
    "rejected": "Returned - reviewer rejected the worksheet",
    "pending": "Open - awaiting human review",
}


def normalise_disposition(value: Optional[str]) -> Optional[str]:
    """Internal disposition for `value` (legacy uppercase values included); None when absent or unknown."""
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    norm = _LEGACY.get(raw.upper(), raw.lower())
    return norm if norm in OUTCOMES else None


def report_outcome(value: Optional[str]) -> tuple[str, str]:
    """(code, report outcome text) for a disposition; no or an unknown value reads as open."""
    code = normalise_disposition(value) or "pending"
    return code, OUTCOMES[code]


def alert_category(rule: str) -> tuple[AlertCategory, Optional[str], bool]:
    """(category, typology label, mapped) for an alert rule; an unmapped rule is OTHER and is logged."""
    spec = get_policy().reporting.alert_categories.get(rule)
    if spec is None:
        logger.warning("disposition report: alert rule %r has no configured category; reported as OTHER", rule)
        return AlertCategory.OTHER, None, False
    return spec.category, spec.typology, True


def category_label(category: AlertCategory, typology: Optional[str], rule: str) -> str:
    name = category.value.replace("_", " ").title()
    return f"{name} - {typology}" if typology else f"{name} - {rule}"


TextCheck = Literal["tipping_off", "prohibited_claim"]


def screen_text(text: Optional[str]) -> list[tuple[TextCheck, str]]:
    """[(check, match)] for a free-text block; empty when it passes both checks."""
    if not text:
        return []
    hits: list[tuple[TextCheck, str]] = [("tipping_off", m) for m in check_tipping_off(text)]
    hits += [("prohibited_claim", m) for m in check_prohibited_claims(text)]
    return hits


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def local_time(value: Optional[str]) -> Optional[str]:
    """`value` (UTC ISO 8601) in the configured display time zone (Asia/Kolkata by default), labelled."""
    dt = parse_iso(value)
    if dt is None:
        return None
    rep = get_policy().reporting
    tz = timezone(timedelta(minutes=rep.display_utc_offset_minutes))
    return f"{dt.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S')} {rep.display_timezone_label}"
