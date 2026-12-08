from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from aegisai.domain.value_objects import DomainModel


class RiskDisposition(StrEnum):
    ACCEPT = "ACCEPT"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"
    DEFER = "DEFER"


class RiskEvaluation(DomainModel):
    disposition: RiskDisposition
    factors: tuple[str, ...] = ()
    uncertainties: tuple[str, ...] = ()
    evaluator_version: str = Field(min_length=1)


def neutral_risk() -> RiskEvaluation:
    return RiskEvaluation(disposition=RiskDisposition.ACCEPT, evaluator_version="none-v1")
