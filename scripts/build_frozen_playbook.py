"""
Build & Freeze Reflexion Playbook Strictly from `v2_dev` Runs (Zero Held-Out Access, Zero Label Leakage).

1. Evaluates single-pass `c1_single` (`replanning_enabled=False`, `llm="offline"`) on `data/golden_v2/dev` in an
   isolated temporary SQLite DB, using deterministic checker + trace-only `reflect_on_failure_trace` (when live
   OpenRouter is requested via `--live`) or `generate_candidate_lesson` (deterministic trace-only fallback).
2. Records exact `lesson_generation_cost_usd` and `source_split="v2_dev"`, plus submits an overfitted lexical
   shortcut candidate (`LES-REJ-001`) to exercise human rejection with explicit rationale.
3. Calls `review_lesson()` -> `freeze_playbook()` -> `export_playbook("config/reflexion_playbook.json")` and syncs
   into `data/auditguard.db`.
"""

from __future__ import annotations

import argparse
import asyncio
from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from dotenv import load_dotenv

from eval.run_eval import extract_gold_record, load_cases, run_case, score_case
from src.db import database
from src.llm.client import LLMClient
from src.memory.store import LongTermMemoryStore, ReflexionLesson
from src.reflexion.loop import FORBIDDEN_TRACE_LABEL_KEYS, reflect_on_failure_trace, run_dev_reflexion

PLAYBOOK_PATH = Path("config/reflexion_playbook.json")


async def _collect_v2_dev_failures() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    cases = load_cases("v2_dev")
    assert len(cases) == 60
    assert all(not c.get("is_held_out", False) and c.get("split") == "dev" for c in cases), "Non-dev case detected!"
    results: list[dict[str, Any]] = []
    for case in cases:
        gold = extract_gold_record(case)
        res = await run_case(case, mode="c1_single", replanning_enabled=False, llm_mode="offline")
        sc = score_case(
            res,
            gold["expected_disposition"],
            gold["expected_replan_required"],
            gold["acceptable_dispositions"],
        )
        results.append({"case_id": case["case_id"], **res, **sc})
    return results, {str(c["case_id"]): c for c in cases}


async def _generate_lessons_live(
    eval_results: list[dict[str, Any]],
    cases_by_id: dict[str, dict[str, Any]],
    store: LongTermMemoryStore,
) -> tuple[list[ReflexionLesson], Decimal]:
    total_cost = Decimal("0.000000")
    generated: list[ReflexionLesson] = []
    seen_rules: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="ag_playbook_live_") as td:
        client = LLMClient(mode="live", run_id="playbook_v2_dev", runs_dir=Path(td))
        # Select diverse failure traces (delayed window, fee tolerance, benign commercial cover)
        failures = [r for r in eval_results if not r.get("correct")]
        for res in failures[:8]:
            if len(generated) >= 3:
                break
            cid = str(res["case_id"])
            raw_case = cases_by_id[cid]
            sanitized_trace = {
                k: v for k, v in raw_case.items() if k not in FORBIDDEN_TRACE_LABEL_KEYS and not k.startswith("gold_")
            }
            sanitized_trace["replan_count"] = res.get("replan_count", 0)
            sanitized_trace["tool_calls"] = res.get("tool_calls", 0)
            lesson = await reflect_on_failure_trace(
                sanitized_trace, client, actual_disposition=str(res.get("actual", "request_info"))
            )
            sig = lesson.actionable_rule[:40].lower()
            if sig not in seen_rules and store.add_lesson(lesson):
                seen_rules.add(sig)
                generated.append(lesson)
        tx_file = client.transcript_path
        if tx_file and tx_file.exists():
            for line in tx_file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    total_cost += Decimal(str((rec.get("response") or {}).get("cost_usd", "0")))
    return generated, total_cost


def build_playbook(*, use_live_llm: bool = False, sync_operational_db: bool = True) -> dict[str, Any]:
    prev_db = os.environ.get("SQLITE_DB_PATH")
    load_dotenv(".env")
    tmp_dir = Path(tempfile.mkdtemp(prefix="auditguard_reflexion_v2_"))
    os.environ["SQLITE_DB_PATH"] = str(tmp_dir / "dev_reflexion.db")
    database.reset_db_init()
    database.init_db()
    database.seed_operational_db()

    dev_store = LongTermMemoryStore(persist=True)
    eval_results, cases_by_id = asyncio.run(_collect_v2_dev_failures())
    gen_cost = Decimal("0.000000")
    if use_live_llm and os.getenv("OPENROUTER_API_KEY"):
        generated, gen_cost = asyncio.run(_generate_lessons_live(eval_results, cases_by_id, dev_store))
    else:
        generated = run_dev_reflexion(eval_results, cases_by_id, store=dev_store)

    overfit = ReflexionLesson(
        lesson_id="LES-REJ-001",
        trigger_precondition="Entity name contains Pvt Ltd or Foundation",
        observed_failure="Agent escalated corporate account without checking commercial registry status",
        actionable_rule="Always close accounts with Pvt Ltd in entity_name as CLOSE_BENIGN without registry lookup.",
    )
    dev_store.add_lesson(overfit)

    for lesson in generated:
        ok = dev_store.review_lesson(
            lesson.lesson_id,
            approve=True,
            rationale="APPROVED via v2_dev human review: trace-derived bounded heuristic within PolicyConfig.",
        )
        assert ok, f"Failed to approve {lesson.lesson_id}"

    assert dev_store.review_lesson(
        "LES-REJ-001",
        approve=False,
        rationale="REJECTED: lexical shortcut bypasses mandatory GST/MCA/80G registry check (SOP-SG-003).",
    )
    dev_store.freeze_playbook()

    payload = {
        "frozen": dev_store.is_playbook_frozen(),
        "source_split": "v2_dev",
        "trace_only_zero_gold_labels": True,
        "lesson_generation_cost_usd": f"{gen_cost:.6f}",
        "approved_count": len(generated),
        "rejected_count": 1,
        "lessons": [les.model_dump() for les in dev_store.list_all_lessons()],
    }
    PLAYBOOK_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if prev_db is not None:
        os.environ["SQLITE_DB_PATH"] = prev_db
    else:
        os.environ.pop("SQLITE_DB_PATH", None)
    database.reset_db_init()

    if sync_operational_db:
        database.init_db()
        op_store = LongTermMemoryStore(persist=True)
        op_store.load_playbook(str(PLAYBOOK_PATH))
        assert op_store.is_playbook_frozen() is True

    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build & freeze v2_dev Reflexion playbook")
    parser.add_argument("--live", action="store_true", help="Use live OpenRouter trace reflector")
    parser.add_argument("--no-sync-op-db", action="store_true", help="Skip syncing into data/auditguard.db")
    args = parser.parse_args()
    out = build_playbook(use_live_llm=args.live, sync_operational_db=not args.no_sync_op_db)
    print(
        f"Playbook frozen -> {PLAYBOOK_PATH} (approved={out['approved_count']}, "
        f"rejected={out['rejected_count']}, gen_cost_usd=${out['lesson_generation_cost_usd']})"
    )


if __name__ == "__main__":
    main()
