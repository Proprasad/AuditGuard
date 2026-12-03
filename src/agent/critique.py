"""
Independent critic for C1/C2 worksheets (split out of `hypothesis_eval.py`, audit AG-26).

Structural and semantic critique, separate from the deterministic Verifier v2 checks: unsupported conclusions,
dispositions that contradict the hypothesis outcomes, ignored contradictions, missing regulatory support,
specialist inconsistencies and incomplete investigations.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Optional

from src.core.investigation_contracts import (
    CompetingHypothesisAssessment,
    CriticAssessment,
    CriticChallenge,
    EvidenceClaim,
)


class _ChallengeLog:
    """Critic challenges in order, numbered `CRT-01`, `CRT-02`, ..."""

    def __init__(self) -> None:
        self.items: list[CriticChallenge] = []

    def add(
        self, category: Any, severity: Literal["high", "medium", "low"], desc: str, ev_ids: Sequence[str] = ()
    ) -> None:
        self.items.append(
            CriticChallenge(
                challenge_id=f"CRT-{len(self.items) + 1:02d}",
                category=category,
                severity=severity,
                description=desc,
                evidence_ids=list(ev_ids)[:6],
            )
        )


def _disposition_checks(log: _ChallengeLog, assessment: CompetingHypothesisAssessment, disposition: str) -> None:
    if disposition == "close_benign" and assessment.benign.outcome != "supported":
        log.add(
            "unsupported_benign",
            "high",
            f"Disposition 'close_benign' proposed while benign hypothesis outcome is {assessment.benign.outcome!r}.",
            assessment.benign.contradicting_evidence_ids,
        )
    if disposition == "escalate_str" and assessment.suspicious.outcome == "contradicted":
        log.add(
            "unjustified_suspicious",
            "high",
            "Disposition 'escalate_str' proposed despite suspicious hypothesis being contradicted "
            "by corroborated benign evidence.",
            assessment.benign.supporting_evidence_ids,
        )


def _specialist_inconsistency(
    specialist_findings: Sequence[Mapping[str, Any]], assessment: CompetingHypothesisAssessment
) -> Optional[str]:
    flow_findings = [f for f in specialist_findings if f.get("agent_name") == "flow_tracer"]
    benign_findings = [f for f in specialist_findings if f.get("agent_name") == "benign_investigator"]
    if not (flow_findings and benign_findings):
        return None
    flow_replan = any(bool(f.get("recommended_replan")) for f in flow_findings)
    benign_txt = " ".join(str(f.get("summary") or "").lower() for f in benign_findings)
    benign_claimed = "benign" in benign_txt or "registered" in benign_txt
    if flow_replan and benign_claimed and assessment.benign.outcome != "supported":
        return (
            "flow_tracer flagged unresolved/suspicious flow gap while benign_investigator "
            "suggested benign context without full corroboration."
        )
    return None


def run_independent_critique(
    *,
    assessment: CompetingHypothesisAssessment,
    specialist_findings: Sequence[Mapping[str, Any]],
    claims: Sequence[EvidenceClaim],
    recommended_disposition: str,
    regulatory_citations: Sequence[str],
    degraded_evidence: Sequence[str] = (),
    tool_errors: Sequence[Mapping[str, Any]] = (),
) -> CriticAssessment:
    """
    Independent structural/semantic critique separated from deterministic Verifier v2 checks.
    Flags unsupported conclusions, specialist inconsistencies, ignored contradictions, and gaps.
    """
    log = _ChallengeLog()
    inconsistencies: list[str] = []
    ignored_contradictions: list[str] = []
    reg_gaps: list[str] = []
    uncertain: list[str] = []
    add_challenge = log.add

    bad_claims = [c for c in claims if c.verification_status in ("ungrounded", "wrong_case")]
    if bad_claims:
        add_challenge(
            "unsupported_conclusion",
            "high",
            f"{len(bad_claims)} material claim(s) failed deterministic grounding/case-ownership checks.",
            [eid for c in bad_claims for eid in c.evidence_ids],
        )
    _disposition_checks(log, assessment, recommended_disposition)

    if assessment.unresolved_contradictions:
        ignored_contradictions.extend(assessment.unresolved_contradictions)
        summary_c = "; ".join(assessment.unresolved_contradictions[:2])
        add_challenge(
            "contradictory_evidence",
            "medium",
            f"Unresolved contradiction(s) require reviewer review: {summary_c}",
        )

    if not regulatory_citations:
        reg_gaps.append("No verified regulatory citations attached to support the proposed disposition.")
        add_challenge("missing_regulatory_support", "high", reg_gaps[-1])

    if msg := _specialist_inconsistency(specialist_findings, assessment):
        inconsistencies.append(msg)
        add_challenge("specialist_inconsistency", "medium", msg)

    if tool_errors or assessment.overall_outcome in ("insufficient_evidence", "additional_investigation_required"):
        uncertain.append(f"Overall investigation outcome is {assessment.overall_outcome!r}; human review required.")
        add_challenge(
            "incomplete_investigation",
            "medium" if not tool_errors else "high",
            f"Investigation incomplete (outcome={assessment.overall_outcome}, "
            f"tool_errors={len(tool_errors)}, degraded={len(degraded_evidence)}).",
        )

    challenges = log.items
    high_sev = any(c.severity == "high" for c in challenges)
    return CriticAssessment(
        challenges=challenges,
        inconsistencies_found=inconsistencies,
        ignored_contradictions=ignored_contradictions,
        regulatory_grounding_gaps=reg_gaps,
        uncertain_findings=uncertain,
        passed_independent_critique=not high_sev,
        requires_additional_investigation=assessment.overall_outcome == "additional_investigation_required",
    )
