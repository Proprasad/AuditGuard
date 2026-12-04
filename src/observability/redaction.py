"""
Log / telemetry redaction. Everything shipped to Loki (or any external sink) passes through `redact_for_logs`:
PII (PAN/phone/Aadhaar/GSTIN/long numbers), account identifiers, JWTs, approval tokens, API keys and
free-text analyst notes are masked or dropped. High-cardinality IDs are never used as metric labels.
"""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from src.guardrails.guardrails import mask_pii

REDACTED = "[REDACTED]"
_SENSITIVE_KEYS = {
    "notes",
    "reviewer_notes",
    "analyst_notes",
    "recommendation_rationale",
    "rationale",
    "memo",
    "memo_text",
    "kyc_notes",
    "password",
    "token",
    "access_token",
    "approval_token",
    "hmac_token",
    "secret",
    "authorization",
    "api_key",
    "kyc_summaries",
    "entity_name",
    "full_name",
    "customer_id",
}
_ACCOUNT_ID = re.compile(r"\bACC-[A-Z0-9\-]+\b")
_CUSTOMER_ID = re.compile(r"\bCUST-[A-Z0-9\-]+\b")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")
_APPROVAL = re.compile(r"\bAPPROVE:[A-Za-z0-9:\-_]+")
_API_KEY = re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b")


def _mask_account(match: re.Match[str]) -> str:
    value = match.group(0)
    return f"ACC-***{value[-4:]}"


def _mask_customer(match: re.Match[str]) -> str:
    value = match.group(0)
    return f"CUST-***{value[-4:]}"


def redact_text(text: str) -> str:
    out = _JWT.sub(REDACTED, text)
    out = _APPROVAL.sub(REDACTED, out)
    out = _API_KEY.sub(REDACTED, out)
    out = _ACCOUNT_ID.sub(_mask_account, out)
    out = _CUSTOMER_ID.sub(_mask_customer, out)
    masked, _ = mask_pii(out)
    return masked


def _redact_dict(value: dict[Any, Any], redact: Callable[[Any, str], Any]) -> dict[Any, Any]:
    """Redact values and string keys (evidence registries are keyed by account ids); masked keys stay distinct."""
    out: dict[Any, Any] = {}
    for k, v in value.items():
        masked = redact_text(k) if isinstance(k, str) else k
        name, n = masked, 2
        while name in out:
            name, n = f"{masked}#{n}", n + 1
        out[name] = redact(v, str(k))
    return out


def redact_for_logs(value: Any, key: str = "") -> Any:
    if key.lower() in _SENSITIVE_KEYS:
        return REDACTED
    if isinstance(value, dict):
        return _redact_dict(value, redact_for_logs)
    if isinstance(value, (list, tuple)):
        return [redact_for_logs(v, key) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


# ── Trace and transcript payloads (audit area 10) ─────────────────────────────────────────────────────────────────
# Trace spans and run transcripts keep the reasoning text (it is what they exist to show) but never personal data or
# secrets: every string is redacted as for logs, and personal fields are masked both as dict keys and where a tool
# result quotes them inside message text as JSON (`"full_name": "..."`).
_PAYLOAD_KEYS = _SENSITIVE_KEYS - {"recommendation_rationale", "rationale"}
_PERSONAL_FIELDS = ("full_name", "entity_name", "kyc_notes", "memo_text", "memo", "customer_name", "notes")
_EMBEDDED_FIELD = re.compile(
    r'(\\?"(?:' + "|".join(_PERSONAL_FIELDS) + r')\\?"\s*:\s*)\\?"(?:[^"\\]|\\.)*?\\?"'
)


def redact_embedded_fields(text: str) -> str:
    """Mask personal JSON fields quoted inside free text (tool output embedded in an LLM message)."""
    return _EMBEDDED_FIELD.sub(lambda m: f'{m.group(1)}"{REDACTED}"', text)


def redact_payload(value: Any, key: str = "") -> Any:
    """Redaction for trace attributes and transcripts: secrets and personal fields masked, reasoning text kept."""
    if key.lower() in _PAYLOAD_KEYS:
        return REDACTED
    if isinstance(value, dict):
        return _redact_dict(value, redact_payload)
    if isinstance(value, (list, tuple)):
        return [redact_payload(v, key) for v in value]
    if isinstance(value, str):
        return redact_text(redact_embedded_fields(value))
    return value
