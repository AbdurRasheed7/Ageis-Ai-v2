from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from aegisai.domain.entities import ActionProposal, ApprovalRecord, DecisionRecord
from aegisai.domain.enums import DecisionOutcome
from aegisai.domain.value_objects import DomainModel, ResourceIdentity, ResourcePrecondition


class TrustedIdempotencyScope(DomainModel):
    acting_principal_id: str = Field(min_length=1)
    subject_principal_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    endpoint: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)


class EvaluationRequest(DomainModel):
    request_id: str = Field(min_length=1)
    credential_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    agent_registration_version_id: str = Field(min_length=1)
    tool_operation_registration_version_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    resource: ResourceIdentity
    arguments: dict[str, Any]
    declared_intent: str | None = None
    resource_preconditions: tuple[ResourcePrecondition, ...] = ()
    requested_expires_at: datetime | None = None
    subject_principal_id: str | None = None
    delegation_grant_id: str | None = None
    endpoint: str = Field(default="/actions/evaluate", min_length=1)
    context_refs: tuple[str, ...] = ()


class EvaluationResult(DomainModel):
    outcome: DecisionOutcome
    disposition: str = Field(min_length=1)
    action: ActionProposal | None = None
    decision: DecisionRecord | None = None
    approval: ApprovalRecord | None = None
    request_hash: str = Field(min_length=1)
    action_fingerprint: str = Field(min_length=1)
    reused_existing_workflow: bool = False
    operation_occurred: bool = False
