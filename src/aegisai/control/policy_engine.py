from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import ValidationError

from aegisai.domain.enums import DecisionOutcome
from aegisai.domain.policies import (
    PolicyDocument,
    PolicyEvaluationContext,
    PolicyEvaluationResult,
    PolicyRule,
)


def _defer(reason_code: str) -> PolicyEvaluationResult:
    return PolicyEvaluationResult(outcome=DecisionOutcome.DEFER, reason_code=reason_code)


def _parse_policy(policy: PolicyDocument | Mapping[str, Any]) -> PolicyDocument | None:
    try:
        return policy if isinstance(policy, PolicyDocument) else PolicyDocument.model_validate(policy)
    except (TypeError, ValidationError):
        return None


def evaluate_policies(
    policies: Sequence[PolicyDocument | Mapping[str, Any]] | None,
    context: PolicyEvaluationContext,
) -> PolicyEvaluationResult:
    """Evaluate applicable policies with hard-deny dominance.

    For ordinary rules, explicit priority wins over specificity. Specificity is
    the tie-breaker when priorities are equal. Equal-priority/equal-specificity
    ordinary conflicts resolve to DENY.
    """

    if policies is None:
        return _defer("POLICY_UNRESOLVED")

    applicable: list[PolicyRule] = []
    for raw_policy in policies:
        policy = _parse_policy(raw_policy)
        if policy is None:
            return _defer("POLICY_MALFORMED")
        if policy.tenant_id != context.tenant_id or policy.environment != context.environment:
            continue
        applicable.extend(rule for rule in policy.rules if rule.scope.matches(context))

    if not applicable:
        return _defer("NO_APPLICABLE_POLICY")

    hard_denies = [rule for rule in applicable if rule.hard_deny]
    if hard_denies:
        selected = max(hard_denies, key=lambda rule: (rule.priority, rule.scope.specificity, rule.rule_id))
        return PolicyEvaluationResult(
            outcome=DecisionOutcome.DENY,
            reason_code=selected.reason_code,
            matched_rule_id=selected.rule_id,
            applicable_rule_ids=tuple(sorted(rule.rule_id for rule in applicable)),
        )

    highest_priority = max(rule.priority for rule in applicable)
    priority_rules = [rule for rule in applicable if rule.priority == highest_priority]
    highest_specificity = max(rule.scope.specificity for rule in priority_rules)
    candidates = [rule for rule in priority_rules if rule.scope.specificity == highest_specificity]
    effects = {rule.effect for rule in candidates}
    if len(effects) > 1:
        return PolicyEvaluationResult(
            outcome=DecisionOutcome.DENY,
            reason_code="ORDINARY_POLICY_CONFLICT",
            applicable_rule_ids=tuple(sorted(rule.rule_id for rule in applicable)),
        )

    selected = min(candidates, key=lambda rule: rule.rule_id)
    return PolicyEvaluationResult(
        outcome=selected.effect,
        reason_code=selected.reason_code,
        matched_rule_id=selected.rule_id,
        applicable_rule_ids=tuple(sorted(rule.rule_id for rule in applicable)),
    )


def evaluate_policy(
    policy: PolicyDocument | Mapping[str, Any] | None,
    context: PolicyEvaluationContext,
) -> PolicyEvaluationResult:
    return evaluate_policies(None if policy is None else (policy,), context)
