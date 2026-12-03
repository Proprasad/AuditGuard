"""
Recover tool calls that a model wrote into its text instead of the `tool_calls` field.

Qwen-family models served by some OpenAI-compatible local servers (oMLX) occasionally emit their native call syntax as
plain text once the context is long:

    <tool_call>
    <function=finish>
    <parameter=recommended_disposition>
    escalate_str
    </parameter>
    </function>
    </tool_call>

Left as text, the agent loop sees no call and the run ends as a forced request_info. The recovered calls are ordinary
model output: they go through the same RBAC, bounds, budget and verifier checks as structured calls.
"""

from __future__ import annotations

import json
import re
from typing import Any

_BLOCK_RE = re.compile(r"<tool_call>\s*(.*?)\s*(?:</tool_call>|$)", re.DOTALL)
_FUNCTION_RE = re.compile(r"<function=([A-Za-z_][A-Za-z0-9_]*)>(.*?)(?:</function>|$)", re.DOTALL)
_PARAM_RE = re.compile(r"<parameter=([A-Za-z_][A-Za-z0-9_]*)>\s*(.*?)\s*</parameter>", re.DOTALL)

__all__ = ["extract_text_tool_calls"]


def _value(raw: str) -> Any:
    """
    Objects, lists, booleans and null are JSON-decoded. Numbers stay strings, so a confidence or INR figure reaches
    `Decimal` exactly (no float), and integer parameters are coerced by schema as for structured calls.
    """
    if raw[:1] in ("[", "{") or raw in ("true", "false", "null"):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return raw


def extract_text_tool_calls(text: str) -> tuple[list[dict[str, Any]], str]:
    """Return `(OpenAI-style tool_calls, text with the call blocks removed)`; no blocks means `([], text)`."""
    if "<tool_call>" not in text:
        return [], text
    calls: list[dict[str, Any]] = []
    for block in _BLOCK_RE.findall(text):
        for name, body in _FUNCTION_RE.findall(block):
            args = {key: _value(val) for key, val in _PARAM_RE.findall(body)}
            calls.append(
                {
                    "id": f"text_call_{len(calls)}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args, sort_keys=True)},
                }
            )
    if not calls:
        return [], text
    return calls, _BLOCK_RE.sub("", text).strip()
