"""
Recover a `finish` call whose structure a local Qwen model garbled (seen on golden_v3_sg dev with
`Qwen3.5-9B-OptiQ-4bit`, 2026-12-01).

The model mixes its native `<parameter=NAME>` syntax into JSON arguments once the context is long:

  * a hypothesis arrives as a JSON string, sometimes with the next fields (`"benign_hypothesis": {...}`) and further
    `<parameter=missing_evidence>` blocks swallowed into the same string;
  * a hypothesis arrives as `<parameter=explanation>...` text while its other fields (`confidence`,
    `supporting_evidence`, ...) are hoisted to the top level;
  * lists arrive as Python/JSON list literals inside strings (`"['PATH-1', 'PATH-2']"`).

Only what the model wrote is rearranged: nothing is invented, a field the model never produced stays missing (schema
validation then asks for a repair), and the recovered worksheet still goes through the deterministic verifier.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

HYPOTHESIS_KEYS = ("suspicious_hypothesis", "benign_hypothesis")
_HYPOTHESIS_FIELDS = ("explanation", "confidence", "supporting_evidence", "contradicting_evidence", "evidence_ids")
_TOP_LEVEL_FIELDS = (
    "recommended_disposition",
    "confidence_score",
    "recommendation_rationale",
    *HYPOTHESIS_KEYS,
    "missing_evidence",
    "regulatory_citations",
)
_TAG_RE = re.compile(r"<parameter=([A-Za-z_][A-Za-z0-9_]*)>")
_CLOSE_RE = re.compile(r"\s*</parameter>\s*$")
_DECODER = json.JSONDecoder()


def _literal(value: Any) -> Any:
    """`"[...]"` / `"{...}"` strings -> the list/object they spell (JSON first, then a Python literal); else as is."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if text[:1] not in ("[", "{"):
        return value
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return value
    return parsed if isinstance(parsed, (list, dict)) else value


def _split_tags(text: str) -> tuple[str, list[tuple[str, str]]]:
    """`head <parameter=a>x</parameter> <parameter=b>y` -> (`head`, [(a, x), (b, y)]); closing tags are optional."""
    marks = list(_TAG_RE.finditer(text))
    if not marks:
        return text, []
    head = text[: marks[0].start()]
    params = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        params.append((m.group(1), _CLOSE_RE.sub("", text[m.end() : end]).strip()))
    return head, params


_PAIRS = {"}": "{", "]": "["}
_CLOSERS = {"{": "}", "[": "]"}


def _balance_brackets(text: str) -> str:
    """
    Repair closing-bracket order outside strings (`..."}]` written for `..."]}`): a closer that does not match the
    innermost open bracket closes the brackets above its match first; unmatched closers are dropped and brackets
    still open at the end are closed. Only the model's own characters are reordered.
    """
    out: list[str] = []
    stack: list[str] = []
    in_str = escaped = False
    for ch in text:
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in _CLOSERS:
            stack.append(ch)
        elif ch in _PAIRS:
            if _PAIRS[ch] not in stack:
                continue
            while stack[-1] != _PAIRS[ch]:
                out.append(_CLOSERS[stack.pop()])
            stack.pop()
        out.append(ch)
    out.extend(_CLOSERS[b] for b in reversed(stack))
    return "".join(out)


def _leading_object_and_rest(text: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """`{...}, "k": v, ...}` -> (first object, the trailing `"k": v` pairs parsed as an object when possible)."""
    stripped = text.strip()
    if not stripped.startswith("{"):
        return None, {}
    try:
        first, end = _DECODER.raw_decode(stripped)
    except json.JSONDecodeError:
        try:  # mis-ordered closing brackets: decode the balanced text as one object
            balanced = _balance_brackets(stripped)
            first, end = _DECODER.raw_decode(balanced)
            stripped = balanced
        except json.JSONDecodeError:
            return None, {}
    rest = stripped[end:].strip().lstrip(",").strip()
    extra: dict[str, Any] = {}
    if rest.startswith('"'):
        for candidate in ("{" + rest, "{" + rest.rstrip("}").rstrip() + "}"):
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                extra = parsed
                break
    return (first if isinstance(first, dict) else None), extra


def _repair_hypothesis_string(key: str, text: str, out: dict[str, Any]) -> None:
    head, params = _split_tags(text)
    hyp, extra = _leading_object_and_rest(head)
    if hyp is None and head.strip():
        hyp = _literal(head) if head.strip()[:1] == "{" else None
    tag_hyp = {name: _literal(val) for name, val in params if name in _HYPOTHESIS_FIELDS}
    if hyp is None and tag_hyp:
        hyp = {}
    if isinstance(hyp, dict):
        out[key] = {**tag_hyp, **hyp}
    for name, val in [*extra.items(), *((n, v) for n, v in params if n in _TOP_LEVEL_FIELDS)]:
        if name not in out or (name in HYPOTHESIS_KEYS and not isinstance(out.get(name), dict)):
            out[name] = _literal(val)


def repair_finish_arguments(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of `raw` with garbled hypothesis strings, hoisted fields and list literals restored."""
    out = {k: _literal(v) if k not in HYPOTHESIS_KEYS else v for k, v in raw.items()}
    for key in HYPOTHESIS_KEYS:
        if isinstance(out.get(key), str):
            _repair_hypothesis_string(key, out[key], out)
    hoisted = {f: out.pop(f) for f in _HYPOTHESIS_FIELDS if f in out}
    if hoisted:
        # Fields of a hypothesis the model wrote at the top level belong to the one it left incomplete.
        target = next((k for k in HYPOTHESIS_KEYS if isinstance(out.get(k), dict) and "confidence" not in out[k]), None)
        if target is not None:
            out[target] = {**hoisted, **out[target]}
    for key in HYPOTHESIS_KEYS:
        if isinstance(out.get(key), dict):
            out[key] = {k: _literal(v) for k, v in out[key].items()}
    if isinstance(out.get("missing_evidence"), str) and out["missing_evidence"].strip():
        out["missing_evidence"] = [out["missing_evidence"].strip()]
    return out


def _filled(value: Any) -> bool:
    return value not in (None, "", [], {})


def merge_finish_attempts(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """
    A repair `finish` often resends only the fields the model changed (seen with local Qwen: the corrected rationale
    without `recommended_disposition`). Fields it leaves out or empty keep the model's own value from its previous
    `finish` in the same run; hypotheses merge per field. Nothing is invented, and the merged worksheet is validated
    and verified exactly like a complete call.
    """
    prev = repair_finish_arguments(previous) if previous else {}
    cur = repair_finish_arguments(current)
    merged = dict(prev)
    for key, value in cur.items():
        if not _filled(value):
            continue
        if key in HYPOTHESIS_KEYS and isinstance(value, dict) and isinstance(prev.get(key), dict):
            merged[key] = {**prev[key], **{k: v for k, v in value.items() if _filled(v)}}
        else:
            merged[key] = value
    return merged
