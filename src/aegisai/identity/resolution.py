from __future__ import annotations

from datetime import datetime

from aegisai.domain.value_objects import ResourceIdentity
from aegisai.identity.models import DelegationGrant, DelegationScope, Principal


def delegation_allows(
    grant: DelegationGrant,
    *,
    subject_principal_id: str,
    acting_principal_id: str,
    tenant_id: str,
    environment: str,
    task_id: str,
    operation: str,
    resource: ResourceIdentity,
    now: datetime,
) -> bool:
    if grant.subject_principal_id != subject_principal_id or grant.acting_principal_id != acting_principal_id:
        return False
    requested = DelegationScope(
        tenant_id=tenant_id,
        environment=environment,
        task_id=task_id,
        operation=operation,
        resource_kind=resource.kind,
        resource_id=resource.canonical_id,
    )
    return grant.permits_scope(requested, now)


def principal_matches_task(principal: Principal, *, tenant_id: str, environment: str) -> bool:
    return principal.tenant_id == tenant_id and principal.environment == environment and principal.active
