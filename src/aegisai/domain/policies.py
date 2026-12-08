from __future__ import annotations

from datetime import datetime

from pydantic import Field, field_validator, model_validator

from .enums import DecisionOutcome, PrincipalType
from .value_objects import DomainModel, canonical_scope_value


class OperationScope(DomainModel):
    tool_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)

    @field_validator("tool_id", "operation")
    @classmethod
    def validate_value(cls, value: str, info: object) -> str:
        field_name = getattr(info, "field_name", "scope value")
        return canonical_scope_value(value, field_name)


class ResourceScope(DomainModel):
    kind: str = Field(min_length=1)
    canonical_id: str = Field(min_length=1)

    @field_validator("kind", "canonical_id")
    @classmethod
    def validate_value(cls, value: str, info: object) -> str:
        field_name = getattr(info, "field_name", "scope value")
        return canonical_scope_value(value, field_name)


class ApprovalAuthorityPolicy(DomainModel):
    authority_policy_id: str = Field(min_length=1)
    authority_policy_version_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    operation_scope: OperationScope
    resource_scope: ResourceScope | None = None
    eligible_principal_types: frozenset[PrincipalType] = frozenset({PrincipalType.HUMAN})
    eligible_credential_types: frozenset[str] = frozenset({"HUMAN_INTERACTIVE"})
    minimum_assurance_level: str = Field(default="basic", min_length=1)
    required_roles: frozenset[str] = frozenset()
    required_scopes: frozenset[str] = frozenset()
    self_approval_prohibited: bool = True
    created_at: datetime
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    applicable_policy_activation_id: str | None = None
    content_hash: str = Field(min_length=1)

    @field_validator("required_scopes")
    @classmethod
    def validate_required_scopes(cls, value: frozenset[str]) -> frozenset[str]:
        return frozenset(canonical_scope_value(scope, "required scope") for scope in value)

    def applies_to(
        self,
        *,
        tenant_id: str,
        environment: str,
        tool_id: str,
        operation: str,
        resource_kind: str,
        resource_id: str,
    ) -> bool:
        if self.tenant_id != tenant_id or self.environment != environment:
            return False
        if self.operation_scope != OperationScope(tool_id=tool_id, operation=operation):
            return False
        return self.resource_scope is None or self.resource_scope == ResourceScope(
            kind=resource_kind, canonical_id=resource_id
        )

    def is_valid_configuration(self) -> bool:
        return (
            self.eligible_principal_types == frozenset({PrincipalType.HUMAN})
            and self.eligible_credential_types == frozenset({"HUMAN_INTERACTIVE"})
            and bool(self.minimum_assurance_level)
            and self.self_approval_prohibited
            and all(bool(role) for role in self.required_roles)
            and all(bool(scope) for scope in self.required_scopes)
        )


class PolicyScope(DomainModel):
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    principal_type: PrincipalType | None = None
    agent_id: str | None = Field(default=None, min_length=1)
    tool_id: str | None = Field(default=None, min_length=1)
    operation: str | None = Field(default=None, min_length=1)
    resource_kind: str | None = Field(default=None, min_length=1)

    @property
    def specificity(self) -> int:
        return sum(
            value is not None
            for value in (
                self.principal_type,
                self.agent_id,
                self.tool_id,
                self.operation,
                self.resource_kind,
            )
        )

    def matches(self, context: "PolicyEvaluationContext") -> bool:
        return (
            self.tenant_id == context.tenant_id
            and self.environment == context.environment
            and (self.principal_type is None or self.principal_type == context.principal_type)
            and (self.agent_id is None or self.agent_id == context.agent_id)
            and (self.tool_id is None or self.tool_id == context.tool_id)
            and (self.operation is None or self.operation == context.operation)
            and (self.resource_kind is None or self.resource_kind == context.resource_kind)
        )


class PolicyRule(DomainModel):
    rule_id: str = Field(min_length=1)
    effect: DecisionOutcome
    hard_deny: bool = False
    priority: int = Field(default=0, ge=0)
    scope: PolicyScope
    reason_code: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_hard_deny(self) -> "PolicyRule":
        if self.hard_deny and self.effect != DecisionOutcome.DENY:
            raise ValueError("hard deny rules must have DENY effect")
        return self


class PolicyDocument(DomainModel):
    policy_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    rules: tuple[PolicyRule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_rule_scope(self) -> "PolicyDocument":
        if any(
            rule.scope.tenant_id != self.tenant_id or rule.scope.environment != self.environment
            for rule in self.rules
        ):
            raise ValueError("policy rule scope must match the policy tenant and environment")
        return self


class PolicyVersion(DomainModel):
    policy_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    document: PolicyDocument
    created_at: datetime
    created_by: str = Field(min_length=1)


class PolicyActivation(DomainModel):
    activation_id: str = Field(min_length=1)
    policy_version_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    activation_sequence: int = Field(ge=1)
    activated_at: datetime
    activated_by: str = Field(min_length=1)
    predecessor_version_id: str | None = None


class PolicyEvaluationContext(DomainModel):
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    principal_type: PrincipalType | None = None
    agent_id: str = Field(min_length=1)
    tool_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    resource_kind: str = Field(min_length=1)


class PolicyEvaluationResult(DomainModel):
    outcome: DecisionOutcome
    reason_code: str = Field(min_length=1)
    matched_rule_id: str | None = None
    applicable_rule_ids: tuple[str, ...] = ()
