"""
Token accounting for recorded LLM calls (audit area 3): where each agent's prompt tokens go, and how often a reply was
cut off at `max_tokens`.

Reads a cassette or a run transcript (JSONL records with `request.messages` and a response carrying `usage` and
`finish_reason`). The provider reports one `prompt_tokens` total per call; it is split across message parts in
proportion to their character counts (an estimate, labelled as such).

    python -m eval.prompt_tokens eval/cassettes/e1_smoke_v3_10.jsonl
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

_AGENT_RE = re.compile(r"AGENT=([a-z0-9_]+)")


def _agent(messages: list[dict[str, Any]]) -> str:
    sys_text = str(messages[0].get("content", "")) if messages else ""
    m = _AGENT_RE.search(sys_text)
    return m.group(1) if m else ("judge" if "Quality Judge" in sys_text else "other")


def _part(msg: dict[str, Any], index: int) -> str:
    role = str(msg.get("role", ""))
    if role == "system":
        return "system_prompt"
    if role == "user":
        return "alert_and_instructions" if index <= 1 else "user_followup"
    if role == "assistant":
        return "assistant_turns"
    if role == "tool":
        return f"tool:{msg.get('name', 'unknown')}"
    return role or "unknown"


def _text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    text = content if isinstance(content, str) else json.dumps(content or "", default=str)
    if msg.get("tool_calls"):
        text += json.dumps(msg["tool_calls"], default=str)
    return text


def analyse(path: Path) -> dict[str, Any]:
    per_agent: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "truncated": 0, "parts": defaultdict(float),
    })
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        req = rec.get("request") or {}
        resp = rec.get("response") or {}
        messages = list(req.get("messages") or [])
        usage = resp.get("usage") or {}
        agent = _agent(messages)
        a = per_agent[agent]
        a["calls"] += 1
        prompt_tokens = int(usage.get("prompt_tokens") or rec.get("prompt_tokens") or 0)
        a["prompt_tokens"] += prompt_tokens
        a["completion_tokens"] += int(usage.get("completion_tokens") or rec.get("completion_tokens") or 0)
        a["truncated"] += int(str(resp.get("finish_reason", "")) == "length")
        sizes = [(_part(m, i), len(_text(m))) for i, m in enumerate(messages)]
        total = sum(n for _, n in sizes) or 1
        for part, n in sizes:
            a["parts"][part] += prompt_tokens * n / total
    out: dict[str, Any] = {}
    for agent, a in sorted(per_agent.items()):
        pt = a["prompt_tokens"] or 1
        parts = {p: round(v / pt, 4) for p, v in sorted(a["parts"].items(), key=lambda kv: -kv[1])}
        out[agent] = {
            "calls": a["calls"], "mean_prompt_tokens": round(a["prompt_tokens"] / max(a["calls"], 1), 1),
            "mean_completion_tokens": round(a["completion_tokens"] / max(a["calls"], 1), 1),
            "truncated_at_max_tokens": a["truncated"], "prompt_token_share_estimate": parts,
        }
    return out


def main() -> None:
    sys.stdout.write(json.dumps(analyse(Path(sys.argv[1])), indent=1) + "\n")


if __name__ == "__main__":
    main()
