"""
Replayed tool-call arguments must equal what the live client parsed (`json.loads`: numbers are floats).

The cassette line is read with Decimal numbers; without re-parsing `raw_arguments`, an agent that echoes an argument
(e.g. a schema-validation message quoting `0.72` vs `Decimal('0.72')`) builds a request the recording never made, and
replay misses (seen on the golden_v2 smoke cassette, 2026-12-04).
"""

from __future__ import annotations

import json
from pathlib import Path

from src.llm.replay import CassetteStore
from src.llm.schemas import ChatResponse, ToolCallRequest


def _store(tmp_path: Path, response: ChatResponse) -> CassetteStore:
    path = tmp_path / "c.jsonl"
    writer = CassetteStore(mode="record", cassette_path=path, runs_dir=tmp_path / "runs")
    writer.record_cassette_sync("k1", {"messages": []}, response)
    return CassetteStore(mode="replay", cassette_path=path, runs_dir=tmp_path / "runs")


def test_replayed_arguments_match_live_parsing(tmp_path: Path) -> None:
    raw = '{"confidence_score": 0.72, "nested": {"x": 1.5, "n": 3}, "items": [0.1, "a"]}'
    live = json.loads(raw)
    call = ToolCallRequest(id="c1", name="finish", arguments=live, raw_arguments=raw)
    replayed = _store(tmp_path, ChatResponse(text="", tool_calls=[call])).lookup_sync("k1")
    args = replayed.tool_calls[0].arguments
    assert args == live and repr(args) == repr(live)
    assert type(args["confidence_score"]) is float and type(args["nested"]["x"]) is float
    assert replayed.from_cassette


def test_replay_keeps_live_handling_of_invalid_or_missing_raw_arguments(tmp_path: Path) -> None:
    bad = ToolCallRequest(id="c1", name="finish", arguments={"_invalid_json": "{oops"}, raw_arguments="{oops")
    no_raw = ToolCallRequest(id="c2", name="calc", arguments={"op": "sum"}, raw_arguments="")
    replayed = _store(tmp_path, ChatResponse(text="", tool_calls=[bad, no_raw])).lookup_sync("k1")
    assert replayed.tool_calls[0].arguments == {"_invalid_json": "{oops"}
    assert replayed.tool_calls[1].arguments == {"op": "sum"}
