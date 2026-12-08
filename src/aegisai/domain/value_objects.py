from __future__ import annotations

from datetime import datetime
from typing import Any

import json
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .enums import PreconditionKind, SideEffectClass


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


class ResourceIdentity(DomainModel):
    kind: str = Field(min_length=1)
    canonical_id: str = Field(min_length=1)

    @field_validator("kind", "canonical_id")
    @classmethod
    def validate_canonical_value(cls, value: str, info: object) -> str:
        return resource_identity_value(
            value,
            getattr(info, "field_name", "resource value"),
            allow_structured_json=getattr(info, "field_name", "") == "canonical_id",
        )


def resource_identity_value(
    value: str,
    field_name: str,
    *,
    allow_structured_json: bool = False,
) -> str:
    normalized = unicodedata.normalize("NFC", value)
    if not normalized or normalized != normalized.strip():
        raise ValueError(f"{field_name} must be non-empty and have no surrounding whitespace")
    for character in normalized:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Cs", "Zl", "Zp"} or (
            category == "Zs" and character != " "
        ):
            raise ValueError(f"{field_name} contains a prohibited non-printing character")
        if character in "*?[]":
            raise ValueError(f"{field_name} contains a prohibited wildcard character")
    if any(character in "{}" for character in normalized):
        if not allow_structured_json:
            raise ValueError(f"{field_name} contains a prohibited wildcard character")
        try:
            parsed = json.loads(normalized)
        except json.JSONDecodeError as error:
            raise ValueError(f"{field_name} contains non-structural braces") from error
        if not isinstance(parsed, dict):
            raise ValueError(f"{field_name} structured identity must be a JSON object")
        canonical = json.dumps(parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if canonical != normalized:
            raise ValueError(f"{field_name} structured identity is not canonical JSON")
    return normalized


def canonical_scope_value(value: str, field_name: str) -> str:
    normalized = unicodedata.normalize("NFC", value)
    if not normalized or normalized != normalized.strip():
        raise ValueError(f"{field_name} must be non-empty and have no surrounding whitespace")
    if normalized.casefold() in {"*", "**", "any", "all"} or any(
        char in normalized for char in "*?[]{}"
    ):
        raise ValueError(f"{field_name} does not support wildcard values")
    return normalized


class ResourcePrecondition(DomainModel):
    kind: PreconditionKind
    expected_value: str = Field(min_length=1)


class ProvenanceReference(DomainModel):
    reference_id: str = Field(min_length=1)
    source_type: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    trust_zone: str = Field(default="Z0", pattern=r"^Z[0-4]$")
    classification: str = Field(default="internal", min_length=1)


class OperationSecurityProfile(DomainModel):
    profile_id: str = Field(min_length=1)
    requires_resource_preconditions: bool = True
    requires_human_approval: bool = False
    requires_intent_verification: bool = False
    requires_durable_audit: bool = True
    decision_ttl_seconds: int = Field(default=300, ge=1)
    side_effect_class: SideEffectClass
    supports_reconciliation: bool = False
    supports_conditional_execution: bool = False
    allow_automatic_retry: bool = False
    required_scopes: frozenset[str] = frozenset()
    requires_risk_evaluation: bool = False
    risk_requires_approval: bool = False
    required_precondition_kinds: frozenset[PreconditionKind] = frozenset()

    @model_validator(mode="after")
    def validate_retry_and_reconciliation(self) -> "OperationSecurityProfile":
        if (
            self.side_effect_class != SideEffectClass.READ_ONLY
            and self.requires_resource_preconditions
            and not self.supports_conditional_execution
        ):
            raise ValueError("state-mutating operations require conditional execution support")
        if self.side_effect_class == SideEffectClass.NON_IDEMPOTENT_WRITE:
            if not self.supports_reconciliation:
                raise ValueError("non-idempotent operations require reconciliation support")
            if self.allow_automatic_retry:
                raise ValueError("non-idempotent operations cannot allow automatic retry")
        if self.risk_requires_approval and not self.requires_risk_evaluation:
            raise ValueError("risk-based approval requires risk evaluation")
        if self.requires_resource_preconditions and not self.required_precondition_kinds:
            return self
        return self

    @field_validator("required_scopes")
    @classmethod
    def validate_required_scopes(cls, value: frozenset[str]) -> frozenset[str]:
        return frozenset(canonical_scope_value(scope, "required scope") for scope in value)


class CanonicalAction(DomainModel):
    subject_principal_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    agent_registration_version_id: str = Field(min_length=1)
    tool_operation_registration_version_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    resource: ResourceIdentity
    arguments: dict[str, Any]
    resource_preconditions: tuple[ResourcePrecondition, ...] = ()
    schema_version: int = Field(default=1, ge=1)
    declared_intent: str | None = None


class ApprovalBinding(DomainModel):
    action_id: str = Field(min_length=1)
    action_fingerprint: str = Field(min_length=1)
    subject_principal_id: str = Field(min_length=1)
    policy_snapshot_hash: str = Field(min_length=1)
    authority_policy_version_id: str = Field(min_length=1)
    expires_at: datetime
