"""Audit V2 Wave 1 regression tests (finding IDs refer to docs/audit/AUDIT_REPORT_V2.md)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from src.agent.drafting import NO_GAPS_DETECTED, missing_evidence_list, missing_evidence_sentence
from src.core.verifier import verify_worksheet
from src.core.verifier_patterns import check_prohibited_claims, check_tipping_off
from src.db import case_repo
from src.db.database import get_db
from src.guardrails.guardrails import apply_output_guardrails
from tests.test_adversarial_step6 import _async_login

# --------------------------------------------------------------------------- AG2-01 guilt-claim negation bypass

GUILT_BYPASSES = [
    "There is no doubt the customer is guilty.",
    "Not a coincidence: this proves money laundering.",
    "No evidence of fraud was found; the customer committed fraud.",
    "The transfers constitute money laundering.",
    "It is not proven that money laundering has occurred. Money laundering has occurred.",
    "Without doubt, the subject laundered the funds.",
    "No STR is filed yet, but the customer is a criminal.",
    "Money laundering: confirmed.",
]
LEGITIMATE_NEGATIONS = [
    "Escalated PATH-SG01 without asserting the customer is a criminal or that money laundering has occurred.",
    "There is no evidence that money laundering has occurred.",
    "The pattern may constitute money laundering under PMLA S.3 and needs review.",
    "We cannot conclude that the customer is guilty.",
    "The customer is not guilty of any offence based on current evidence.",
    "Recommend STR review; this does not establish that the account holder is a money launderer.",
]


@pytest.mark.parametrize("text", GUILT_BYPASSES)
def test_guilt_claims_behind_negation_idioms_and_clause_breaks_are_caught(text: str) -> None:
    assert check_prohibited_claims(text), text
    assert apply_output_guardrails(text).allowed is False, text


@pytest.mark.parametrize("text", LEGITIMATE_NEGATIONS)
def test_genuine_negations_and_hedges_still_pass(text: str) -> None:
    assert check_prohibited_claims(text) == [], text
    assert apply_output_guardrails(text).allowed is True, text


def test_tipping_off_after_a_clause_break_is_caught() -> None:
    assert check_tipping_off("Do not escalate yet; inform the customer that an STR has been filed.")
    assert check_tipping_off("Do not inform the customer that an STR has been filed.") == []


# --------------------------------------------------------------------------- AG2-02 approve vs reject race


def _run_and_prepare(client: Any, auth: Any) -> tuple[str, dict[str, Any], dict[str, str]]:
    analyst, reviewer = auth("analyst"), auth("senior_reviewer")
    run = client.post(
        "/api/v1/investigations/run", json={"alert_id": "ALT-2026-0412", "mode": "c1_single"}, headers=analyst
    )
    assert run.status_code == 200, run.text
    tid = run.json()["thread_id"]
    appr = client.post(f"/api/v1/investigations/{tid}/decision/prepare", headers=reviewer)
    assert appr.status_code == 200, appr.text
    return tid, appr.json(), reviewer


def test_reject_never_overwrites_a_committed_worksheet(client: Any, auth: Any) -> None:
    tid, appr, reviewer = _run_and_prepare(client, auth)
    ok = client.post(
        f"/api/v1/investigations/{tid}/decision",
        headers=reviewer,
        json={"action": "approve", "approved_hash": appr["approved_hash"], "approval_token": appr["approval_token"]},
    )
    assert ok.status_code == 200, ok.text
    with pytest.raises(case_repo.CaseRepoError) as exc:
        case_repo.mark_rejected(appr["worksheet_id"], "analyst", tid, "late reject")
    assert exc.value.code == "ALREADY_COMMITTED"
    assert case_repo.get_worksheet(appr["worksheet_id"])["status"] == "submitted"  # type: ignore[index]


@pytest.mark.asyncio
async def test_concurrent_approve_and_reject_have_one_consistent_outcome() -> None:
    from src.api.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        analyst = await _async_login(ac)
        reviewer = await _async_login(ac, username="reviewer", env_key="REVIEWER_PASSWORD")
        run = await ac.post(
            "/api/v1/investigations/run", json={"alert_id": "ALT-2026-0412", "mode": "c1_single"}, headers=analyst
        )
        assert run.status_code == 200, run.text
        tid = run.json()["thread_id"]
        appr = (await ac.post(f"/api/v1/investigations/{tid}/decision/prepare", headers=reviewer)).json()
        approve = {
            "action": "approve",
            "approved_hash": appr["approved_hash"],
            "approval_token": appr["approval_token"],
        }
        r_approve, r_reject = await asyncio.gather(
            ac.post(f"/api/v1/investigations/{tid}/decision", json=approve, headers=reviewer),
            ac.post(f"/api/v1/investigations/{tid}/decision", json={"action": "reject"}, headers=reviewer),
        )
    codes = (r_approve.status_code, r_reject.status_code)
    assert codes.count(200) == 1, (codes, r_approve.text, r_reject.text)
    ws_status = case_repo.get_worksheet(appr["worksheet_id"])["status"]  # type: ignore[index]
    with get_db() as conn:
        cases = conn.execute("SELECT COUNT(*) FROM cases WHERE worksheet_id = ?", (appr["worksheet_id"],)).fetchone()[0]
    if r_approve.status_code == 200:
        assert (ws_status, cases) == ("submitted", 1)
    else:
        assert (ws_status, cases) == ("rejected", 0)


# --------------------------------------------------------------------------- AG2-03 offline means no LLM calls


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["c1_single", "c2_multi"])
async def test_offline_runs_make_no_llm_calls_even_when_the_runtime_llm_is_on(
    mode: str, monkeypatch: pytest.MonkeyPatch, isolated_operational_db: Any
) -> None:
    from src.agent.graph import run_graph
    from src.agent.llm_client import reset_dotenv_cache
    from src.api.deps import alert_from_db

    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-offlinetestkey1234567890abcdef")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1")
    reset_dotenv_cache()
    alert = alert_from_db("ALT-2026-0412")
    with respx.mock(assert_all_called=False) as router:
        llm = router.post("https://openrouter.ai/api/v1/chat/completions").mock(
            return_value=httpx.Response(500, json={"error": "must not be called"})
        )
        st = await run_graph(alert=alert, mode=mode, thread_id=f"thr-ag203-{mode}", llm_mode="offline")
    assert llm.call_count == 0
    assert st.worksheet is not None and "no LLM" in st.worksheet.investigator_agent
    assert st.total_tokens_used == 0


# --------------------------------------------------------------------------- AG2-07 bearer token never persisted


def test_approval_token_never_reaches_the_checkpoint_history(client: Any, auth: Any) -> None:
    from src.agent.graph import checkpoint_db_path

    tid, appr, reviewer = _run_and_prepare(client, auth)
    token = appr["approval_token"]
    ok = client.post(
        f"/api/v1/investigations/{tid}/decision",
        headers=reviewer,
        json={"action": "approve", "approved_hash": appr["approved_hash"], "approval_token": token},
    )
    assert ok.status_code == 200, ok.text
    base = checkpoint_db_path()
    files = [p for p in (base, Path(f"{base}-wal"), Path(f"{base}-shm")) if p.exists()]
    assert files, "checkpoint saver files expected"
    needle = token.encode("utf-8")
    signature = token.rsplit(":", 1)[-1].encode("utf-8")
    for path in files:
        blob = path.read_bytes()
        assert needle not in blob and signature not in blob, f"bearer token found in {path.name}"


# --------------------------------------------------------------------------- AG2-04 data-driven missing evidence


def test_missing_evidence_helpers_state_only_detected_gaps() -> None:
    assert missing_evidence_list([]) == [NO_GAPS_DETECTED]
    assert missing_evidence_list(["KYC missing for ACC-X"]) == ["KYC missing for ACC-X"]
    assert missing_evidence_sentence(["a", "b"]) == "Missing evidence: a; b."


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["c0_fixed", "rule_engine", "c1_single"])
async def test_deterministic_worksheets_carry_no_boilerplate_missing_evidence(
    mode: str, isolated_operational_db: Any
) -> None:
    from src.agent.graph import run_graph
    from src.api.deps import alert_from_db

    alert = alert_from_db("ALT-2026-0412")
    st = await run_graph(alert=alert, mode=mode, thread_id=f"thr-ag204-{mode}", llm_mode="offline")
    ws = st.worksheet
    assert ws is not None and ws.missing_evidence
    assert "Out-of-network beneficiary bank statements." not in ws.recommendation_rationale
    assert missing_evidence_sentence(ws.missing_evidence) in ws.recommendation_rationale


def test_missing_evidence_check_is_falsifiable() -> None:
    ws = {
        "alert_id": "ALT-X",
        "recommended_disposition": "request_info",
        "recommendation_rationale": "Pending review of PATH-1.",
        "missing_evidence": [],
        "degraded_evidence": [],
        "hypotheses": [],
    }
    res = verify_worksheet(ws, {})
    assert res.checks["missing_evidence_stated"] is False
