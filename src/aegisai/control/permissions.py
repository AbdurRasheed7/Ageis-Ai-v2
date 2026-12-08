from __future__ import annotations

from pydantic import Field

from aegisai.domain.value_objects import DomainModel, OperationSecurityProfile
from aegisai.identity.models import Credential, Principal


class PermissionEvaluation(DomainModel):
    allowed: bool
    required_scopes: frozenset[str] = frozenset()
    missing_scopes: frozenset[str] = frozenset()
    reason_code: str = Field(min_length=1)


def evaluate_permissions(
    principal: Principal,
    credential: Credential,
    profile: OperationSecurityProfile,
) -> PermissionEvaluation:
    required = frozenset(profile.required_scopes)
    missing = frozenset(scope for scope in required if not credential.has_scope(scope))
    if missing:
        return PermissionEvaluation(
            allowed=False,
            required_scopes=required,
            missing_scopes=missing,
            reason_code="MISSING_REQUIRED_SCOPE",
        )
    if not principal.active:
        return PermissionEvaluation(
            allowed=False,
            required_scopes=required,
            reason_code="PRINCIPAL_INACTIVE",
        )
    return PermissionEvaluation(
        allowed=True,
        required_scopes=required,
        reason_code="PERMISSIONS_GRANTED",
    )
