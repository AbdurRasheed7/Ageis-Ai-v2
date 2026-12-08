from __future__ import annotations

from dataclasses import dataclass

from aegisai.control.intent import IntentEvaluation, IntentMatch
from aegisai.control.risk import RiskDisposition, RiskEvaluation
from aegisai.domain.enums import DecisionOutcome
from aegisai.domain.policies import PolicyEvaluationResult
from aegisai.domain.value_objects import OperationSecurityProfile


@dataclass(frozen=True)
class DecisionSynthesis:
    outcome: DecisionOutcome
    disposition: str


def synthesize_decision(
    *,
    policy: PolicyEvaluationResult,
    permissions_allowed: bool,
    permission_reason: str,
    intent: IntentEvaluation,
    risk: RiskEvaluation,
    profile: OperationSecurityProfile,
    approval_available: bool,
) -> DecisionSynthesis:
    if policy.outcome == DecisionOutcome.DENY:
        return DecisionSynthesis(DecisionOutcome.DENY, policy.reason_code)
    if not permissions_allowed:
        return DecisionSynthesis(DecisionOutcome.DENY, permission_reason)
    if policy.outcome == DecisionOutcome.DEFER:
        return DecisionSynthesis(DecisionOutcome.DEFER, policy.reason_code)
    if policy.outcome == DecisionOutcome.REQUIRE_APPROVAL:
        if not approval_available:
            return DecisionSynthesis(DecisionOutcome.DEFER, "APPROVAL_AUTHORITY_UNAVAILABLE")
        return DecisionSynthesis(DecisionOutcome.REQUIRE_APPROVAL, "APPROVAL_REQUIRED_BY_POLICY")
    if profile.requires_intent_verification:
        if intent.match == IntentMatch.MISMATCH:
            return DecisionSynthesis(DecisionOutcome.DENY, "INTENT_MISMATCH")
        if intent.match in {IntentMatch.AMBIGUOUS, IntentMatch.NOT_EVALUATED}:
            return DecisionSynthesis(DecisionOutcome.DEFER, "INTENT_UNCERTAIN")
    if profile.requires_risk_evaluation and risk.disposition == RiskDisposition.DEFER:
        return DecisionSynthesis(DecisionOutcome.DEFER, "RISK_UNAVAILABLE")
    if risk.disposition == RiskDisposition.DENY:
        return DecisionSynthesis(DecisionOutcome.DENY, "RISK_DENIED")
    requires_approval = (
        profile.requires_human_approval
        or profile.risk_requires_approval
        or risk.disposition == RiskDisposition.REQUIRE_APPROVAL
    )
    if requires_approval:
        if not approval_available:
            return DecisionSynthesis(DecisionOutcome.DEFER, "APPROVAL_AUTHORITY_UNAVAILABLE")
        return DecisionSynthesis(DecisionOutcome.REQUIRE_APPROVAL, "APPROVAL_REQUIRED")
    return DecisionSynthesis(DecisionOutcome.ALLOW, "ALLOWED_ALL_MANDATORY_CHECKS_PASSED")
