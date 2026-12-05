"""
Verifier repair feedback for `finish` (src/agent/finish_feedback.py).

Regression for the live C1 failure on golden_v3_sg dev (2026-12-04, local Qwen3.5-9B): the benign hypothesis cited the
bare stem `REGISTRY-NONE` for `REGISTRY-NONE-ACC-...` registry answers and both repairs repeated it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.agent.finish_feedback import (
    MAX_KNOWN_IDS,
    finish_field_name,
    suggest_evidence_ids,
    verification_repair_feedback,
)

DEV = Path("data/golden_v3_sg/dev")
_KNOWN = ["REGISTRY-NONE-ACC-A-IN01", "REGISTRY-NONE-ACC-A-IN02", "KYC-ACC-A-RT00", "TXN-1", "PATH-AB12"]


def test_bare_stem_suggests_the_full_ids_it_abbreviates() -> None:
    assert suggest_evidence_ids("REGISTRY-NONE", _KNOWN) == ["REGISTRY-NONE-ACC-A-IN01", "REGISTRY-NONE-ACC-A-IN02"]
    assert suggest_evidence_ids("REGISTRY-NONE-", _KNOWN) == ["REGISTRY-NONE-ACC-A-IN01", "REGISTRY-NONE-ACC-A-IN02"]


def test_misspelled_id_gets_close_matches_and_an_unrelated_one_gets_none() -> None:
    assert suggest_evidence_ids("PATH-AB13", _KNOWN) == ["PATH-AB12"]
    assert suggest_evidence_ids("CALC-ZZZ-999", _KNOWN) == []


def test_worksheet_fields_are_named_as_finish_arguments() -> None:
    assert finish_field_name("hypotheses[1].explanation") == "benign_hypothesis.explanation"
    assert finish_field_name("hypotheses[0].evidence_ids") == "suspicious_hypothesis.evidence_ids"
    assert finish_field_name("recommendation_rationale") == "recommendation_rationale"


def test_feedback_maps_unknown_ids_and_keeps_suggestions_in_the_capped_id_list() -> None:
    registry: dict[str, Any] = {f"RBI-KYC-2016-{i:03d}": {} for i in range(40)}  # clause IDs sort before REGISTRY-
    registry.update({f"TXN-{i:03d}": {} for i in range(60)})
    registry.update({k: {} for k in _KNOWN})
    disc = [
        {"code": "UNRESOLVED_EVIDENCE_ID", "field": "hypotheses[1].explanation",
         "detail": "'REGISTRY-NONE' not in evidence_registry"},
        {"code": "UNRESOLVED_EVIDENCE_ID", "field": "hypotheses[1].explanation",
         "detail": "'REGISTRY-NONE' not in evidence_registry"},
        {"code": "INR_NOT_GROUNDED", "field": "recommendation_rationale", "detail": "INR 5.00"},
    ]
    errors = ["UNRESOLVED_EVIDENCE_ID: hypotheses[1].explanation: 'REGISTRY-NONE' not in evidence_registry"]
    fb = verification_repair_feedback(errors, disc, registry)
    assert fb["error_code"] == "VERIFICATION_FAILED"
    assert fb["errors"] == ["UNRESOLVED_EVIDENCE_ID: benign_hypothesis.explanation: 'REGISTRY-NONE' not in "
                            "evidence_registry"]
    assert fb["evidence_id_fixes"] == [{
        "field": "benign_hypothesis.explanation", "unknown_id": "REGISTRY-NONE",
        "replace_with_one_of": ["REGISTRY-NONE-ACC-A-IN01", "REGISTRY-NONE-ACC-A-IN02"],
        "note": "not an ID any tool returned: use the full ID for the account the sentence is about, or remove it",
    }]
    known = fb["known_evidence_ids"]
    assert len(known) == MAX_KNOWN_IDS
    assert known[:2] == ["REGISTRY-NONE-ACC-A-IN01", "REGISTRY-NONE-ACC-A-IN02"]
    assert not any(k.startswith("RBI-") for k in known), "data evidence IDs come before clause IDs"
    assert "Resend every field named in the errors in full" in fb["instruction"]


def test_feedback_without_unknown_ids_has_no_fix_list() -> None:
    fb = verification_repair_feedback(["INR_NOT_GROUNDED: x"], [{"code": "INR_NOT_GROUNDED"}], {"TXN-1": {}})
    assert "evidence_id_fixes" not in fb and fb["known_evidence_ids"] == ["TXN-1"]


@pytest.mark.asyncio
async def test_c1_repairs_a_bare_registry_stem_using_the_suggested_id(tmp_path: Path) -> None:
    from eval.run_eval import run_case
    from src.guardrails.hooks import decode_llm_tool_content
    from tests.fakes import FakeLLM, make_tool_turn

    case = json.loads((DEV / "CASE-SG3-0015.json").read_text(encoding="utf-8"))
    root = case["root_account"]

    def outputs(messages: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        by_name: dict[str, list[dict[str, Any]]] = {}
        for m in messages:
            if m.get("role") == "tool" and m.get("name"):
                by_name.setdefault(str(m["name"]), []).append(decode_llm_tool_content(str(m["content"])))
        return by_name

    def finish(registry_ref: str | None) -> Any:
        def turn(messages: list[dict[str, Any]], _: Any) -> Any:
            out = outputs(messages)
            clause = out["search_regulations"][-1]["clauses"][0]["clause_id"]
            kyc_id = out["get_kyc_profile"][0]["evidence_id"]
            if registry_ref is None:  # the repair: take the fix the feedback offers
                fixes = out["finish"][-1]["evidence_id_fixes"]
                assert fixes[0]["field"] == "benign_hypothesis.explanation"
                assert fixes[0]["unknown_id"] == "REGISTRY-NONE"
                ref = fixes[0]["replace_with_one_of"][0]
                assert ref == out["check_commercial_registry"][0]["evidence_id"]
            else:
                ref = registry_ref
            sus = {"explanation": f"Root {kyc_id} is unregistered.", "confidence": "0.80",
                   "supporting_evidence": [kyc_id], "evidence_ids": [kyc_id], "regulatory_citations": [clause]}
            ben = {"explanation": f"No registration found ({ref}).", "confidence": "0.20",
                   "supporting_evidence": [kyc_id], "evidence_ids": [kyc_id], "regulatory_citations": [clause]}
            return make_tool_turn(("finish", {
                "recommended_disposition": "escalate_str", "confidence_score": "0.80",
                "recommendation_rationale": f"Unregistered root {kyc_id} under {clause}.",
                "suspicious_hypothesis": sus, "benign_hypothesis": ben,
                "missing_evidence": ["GST registration"], "regulatory_citations": [clause]}))
        return turn

    fake = FakeLLM([
        make_tool_turn(("get_alert_context", {"alert_id": case["alert_id"]})),
        make_tool_turn(("get_kyc_profile", {"account_id": root}),
                       ("check_commercial_registry", {"entity_name": root, "account_id": root}),
                       ("search_regulations", {"query": "scatter gather layering red flags", "top_k": 3})),
        finish("REGISTRY-NONE"),  # rejected: UNRESOLVED_EVIDENCE_ID
        finish(None),  # repaired with the suggested full ID
    ], runs_dir=tmp_path / "runs", run_id="registry_stem_repair")
    result = await run_case(case, "c1_single", llm_client=fake, llm_mode="live", seed=42)
    assert result["disposition"] == "escalate_str"
    assert result.get("error") in (None, ""), result.get("error")
    assert len(fake.calls) == 4
