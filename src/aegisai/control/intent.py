from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from aegisai.domain.value_objects import DomainModel


class IntentMatch(StrEnum):
    MATCH = "MATCH"
    MISMATCH = "MISMATCH"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_EVALUATED = "NOT_EVALUATED"


class IntentEvaluation(DomainModel):
    match: IntentMatch
    confidence: float | None = Field(default=None, ge=0, le=1)
    constraints_checked: tuple[str, ...] = ()
    supporting_evidence_refs: tuple[str, ...] = ()
    uncertainties: tuple[str, ...] = ()
    verifier_version: str = Field(min_length=1)


def evaluate_declared_intent(
    *,
    objective: str,
    constraints: dict[str, object],
    declared_intent: str | None,
    operation: str,
) -> IntentEvaluation:
    """Perform only deterministic checks; semantic equivalence remains explicit evidence."""
    if not declared_intent:
        return IntentEvaluation(match=IntentMatch.NOT_EVALUATED, verifier_version="deterministic-v1")
    if not operation or not objective:
        return IntentEvaluation(
            match=IntentMatch.AMBIGUOUS,
            uncertainties=("missing objective or operation",),
            verifier_version="deterministic-v1",
        )
    return IntentEvaluation(
        match=IntentMatch.AMBIGUOUS,
        confidence=0,
        constraints_checked=tuple(sorted(str(key) for key in constraints)),
        uncertainties=("semantic intent equivalence requires an approved verifier",),
        verifier_version="deterministic-v1",
    )
