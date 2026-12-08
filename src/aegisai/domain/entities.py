from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .enums import (
    ActionState,
    ApprovalState,
    DecisionApplicability,
    DecisionOutcome,
    ExecutionState,
    ReconciliationState,
    TaskState,
)
from .value_objects import ApprovalBinding, CanonicalAction, DomainModel, ProvenanceReference


class TaskRecord(DomainModel):
    task_id: str = Field(min_length=1)
    subject_principal_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    agent_registration_version_id: str = Field(min_length=1)
    original_request: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    constraints: dict[str, object] = Field(default_factory=dict)
    provenance_refs: tuple[ProvenanceReference, ...] = ()
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    created_at: datetime
    expires_at: datetime | None = None
    state: TaskState = TaskState.ACTIVE
    row_version: int = Field(default=0, ge=0)


class ActionProposal(DomainModel):
    action_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    canonical_action: CanonicalAction
    action_fingerprint: str = Field(min_length=1)
    state: ActionState = ActionState.PROPOSED
    row_version: int = Field(default=0, ge=0)
    created_at: datetime
    expires_at: datetime
    evaluation_started_at_utc: datetime | None = None
    effective_expiry_utc: datetime | None = None
    authorization_binding_hash: str | None = None
    acting_principal_id: str | None = None
    credential_id: str | None = None
    delegation_grant_id: str | None = None


class DecisionRecord(DomainModel):
    decision_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    action_fingerprint: str = Field(min_length=1)
    outcome: DecisionOutcome
    applicability: DecisionApplicability = DecisionApplicability.CREATED
    row_version: int = Field(default=0, ge=0)
    disposition: str = Field(min_length=1)
    policy_snapshot_hash: str = Field(min_length=1)
    registration_snapshot_hash: str = Field(min_length=1)
    created_at: datetime
    expires_at: datetime
    evaluation_started_at_utc: datetime | None = None
    effective_expiry_utc: datetime | None = None
    authorization_binding_hash: str | None = None
    invalidation_reason: str | None = None


class ApprovalRecord(DomainModel):
    approval_id: str = Field(min_length=1)
    binding: ApprovalBinding
    state: ApprovalState = ApprovalState.PENDING
    row_version: int = Field(default=0, ge=0)
    approver_principal_id: str | None = None
    approver_principal_type: str | None = None
    authority_policy_version_id: str = Field(min_length=1)
    created_at: datetime
    decided_at: datetime | None = None
    reason: str | None = None


class ExecutionAttemptRecord(DomainModel):
    execution_id: str = Field(min_length=1)
    execution_attempt_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    decision_id: str = Field(min_length=1)
    approval_id: str | None = None
    subject_principal_id: str = Field(min_length=1)
    acting_principal_id: str = Field(min_length=1)
    execution_worker_principal_id: str = Field(min_length=1)
    action_fingerprint: str = Field(min_length=1)
    execution_idempotency_key: str = Field(min_length=1)
    invocation_token: str = Field(min_length=1)
    state: ExecutionState = ExecutionState.NOT_STARTED
    row_version: int = Field(default=0, ge=0)
    reconciliation_state: ReconciliationState = ReconciliationState.NOT_REQUIRED
    external_operation_id: str | None = None
    attempt_number: int = Field(default=1, ge=1)
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    tenant_id: str | None = None
    environment: str | None = None
    adapter_id: str | None = None
    adapter_capability_version: str | None = None
    policy_snapshot_hash: str | None = None
    registration_snapshot_hash: str | None = None
    resource_precondition_fingerprint: str | None = None
    worker_id: str | None = None
    claim_token: str | None = None
    fencing_epoch: int | None = None
    claim_state: str = "UNCLAIMED"
    claimed_at: datetime | None = None
    lease_expires_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    retry_authorization_id: str | None = None
    operation_occurred: bool | None = None
    result_reference: str | None = None
    error_reference: str | None = None
    audit_stream_id: str | None = None
    claim_event_id: str | None = None
    start_event_id: str | None = None
    outcome_event_id: str | None = None
    authorization_binding_status: str = "VERIFIED"
