from __future__ import annotations

from datetime import datetime

from pydantic import Field, field_validator

from aegisai.domain.enums import CredentialStatus, CredentialType, PrincipalType
from aegisai.domain.value_objects import DomainModel, canonical_scope_value


class Principal(DomainModel):
    principal_id: str = Field(min_length=1)
    principal_type: PrincipalType
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    roles: frozenset[str] = frozenset()
    scopes: frozenset[str] = frozenset()
    active: bool = True
    row_version: int = Field(default=0, ge=0)


class Credential(DomainModel):
    credential_id: str = Field(min_length=1)
    principal_id: str = Field(min_length=1)
    credential_type: CredentialType
    status: CredentialStatus = CredentialStatus.ACTIVE
    credential_hash: str = Field(min_length=1, repr=False)
    assurance_level: str = Field(default="basic", min_length=1)
    scopes: frozenset[str] = frozenset()
    issued_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    rotated_to_credential_id: str | None = None
    row_version: int = Field(default=0, ge=0)

    @field_validator("scopes")
    @classmethod
    def reject_wildcard_scopes(cls, value: frozenset[str]) -> frozenset[str]:
        if any(scope.casefold() in {"*", "**", "any", "all"} or any(char in scope for char in "*?[]{}") for scope in value):
            raise ValueError("credential scopes must be exact and cannot contain wildcards")
        return value

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes and not any(
            value.casefold() in {"*", "**", "any", "all"}
            or any(char in value for char in "*?[]{}")
            for value in self.scopes
        )


class DelegationScope(DomainModel):
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    resource_kind: str = Field(min_length=1)
    resource_id: str = Field(min_length=1)

    @field_validator(
        "tenant_id",
        "environment",
        "task_id",
        "operation",
        "resource_kind",
        "resource_id",
    )
    @classmethod
    def reject_wildcards(cls, value: str) -> str:
        return canonical_scope_value(value, "delegation scope value")


class DelegationGrant(DomainModel):
    grant_id: str = Field(min_length=1)
    subject_principal_id: str = Field(min_length=1)
    acting_principal_id: str = Field(min_length=1)
    scopes: frozenset[str] = frozenset()
    scope: DelegationScope | None = None
    issued_at: datetime
    expires_at: datetime | None = None
    revoked: bool = False
    row_version: int = Field(default=0, ge=0)

    def permits(self, scope: str, now: datetime) -> bool:
        if self.revoked or now < self.issued_at:
            return False
        if self.expires_at is not None and now >= self.expires_at:
            return False
        return scope in self.scopes

    def permits_scope(self, requested: DelegationScope, now: datetime) -> bool:
        if self.revoked or now < self.issued_at:
            return False
        if self.expires_at is not None and now >= self.expires_at:
            return False
        return self.scope is not None and self.scope == requested


def credential_can_approve_human_action(
    principal: Principal,
    credential: Credential,
    now: datetime,
    required_assurance_level: str | None = None,
) -> bool:
    return (
        principal.active
        and credential.principal_id == principal.principal_id
        and principal.principal_type == PrincipalType.HUMAN
        and credential.credential_type == CredentialType.HUMAN_INTERACTIVE
        and credential_is_active(credential, now)
        and (
            required_assurance_level is None
            or credential.assurance_level == required_assurance_level
        )
    )


def credential_is_active(credential: Credential, now: datetime) -> bool:
    if credential.status != CredentialStatus.ACTIVE:
        return False
    if now < credential.issued_at:
        return False
    if credential.expires_at is not None and now >= credential.expires_at:
        return False
    if credential.revoked_at is not None and now >= credential.revoked_at:
        return False
    return True


def human_approval_is_eligible(
    approver: Principal,
    credential: Credential,
    *,
    subject_principal_id: str,
    now: datetime,
    proposer_principal_id: str | None = None,
    execution_worker_principal_id: str | None = None,
    required_assurance_level: str | None = None,
    required_roles: frozenset[str] = frozenset(),
    required_scopes: frozenset[str] = frozenset(),
) -> bool:
    if approver.principal_id in {
        subject_principal_id,
        proposer_principal_id,
        execution_worker_principal_id,
    }:
        return False
    return credential_can_approve_human_action(
        approver,
        credential,
        now,
        required_assurance_level=required_assurance_level,
    ) and required_roles <= approver.roles and all(
        credential.has_scope(scope) for scope in required_scopes
    )
