"""
Settings of the AML Investigation Disposition Report (`config/models.yaml -> reporting`).

Compliance owns these lists, so they live in config, not code:
* `alert_categories`: alert rule (`alerts.rule_triggered`) -> closed `AlertCategory` + a typology label. An unmapped
  rule is reported as `OTHER` with its raw name and a logged warning.
* `regulatory_categories`: FIU-IND reporting buckets a human may record with an STR filing decision. The list is NOT
  verified against current FIU-IND formats (docs/disposition_report.md).
* `str_timeline_passage`: corpus passage the report cites next to the days elapsed since an escalation was committed.
  The report never states a deadline of its own.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AlertCategory(str, Enum):
    TRANSACTION_MONITORING = "TRANSACTION_MONITORING"
    SANCTIONS_SCREENING = "SANCTIONS_SCREENING"
    PEP_SCREENING = "PEP_SCREENING"
    KYC_REVIEW = "KYC_REVIEW"
    ADVERSE_MEDIA = "ADVERSE_MEDIA"
    OTHER = "OTHER"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AlertCategoryRule(_Strict):
    category: AlertCategory
    typology: str = Field(min_length=1)


class ReportingPolicy(_Strict):
    alert_categories: dict[str, AlertCategoryRule] = Field(default_factory=dict)
    regulatory_categories: dict[str, str] = Field(default_factory=dict)  # code -> short description
    str_regulatory_category: str = "STR"  # what a filed STR must be recorded as, unless a reason is given
    str_timeline_passage: Optional[str] = None
    filing_reference_max_length: int = Field(default=64, ge=1, le=256)
    display_utc_offset_minutes: int = Field(default=330, ge=-720, le=840)  # Asia/Kolkata (IST, no DST)
    display_timezone_label: str = "IST"

    @model_validator(mode="after")
    def _str_category_listed(self) -> ReportingPolicy:
        if self.regulatory_categories and self.str_regulatory_category not in self.regulatory_categories:
            raise ValueError(f"str_regulatory_category {self.str_regulatory_category!r} is not a regulatory category")
        return self
