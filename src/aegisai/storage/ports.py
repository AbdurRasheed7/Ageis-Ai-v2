from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol, TypeVar

from aegisai.domain.entities import (
    ActionProposal,
    ApprovalRecord,
    DecisionRecord,
    ExecutionAttemptRecord,
    TaskRecord,
)
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    DecisionApplicability,
    ExecutionState,
    TaskState,
)
from aegisai.domain.registrations import (
    AgentRegistrationVersion,
    ToolOperationRegistrationVersion,
)
from aegisai.identity.models import Credential, DelegationGrant, Principal

from .models import AuditEventRecord, AuditVerificationResult, IdempotencyRecord, ScopedIdempotencyRecord
from aegisai.domain.policies import ApprovalAuthorityPolicy, PolicyActivation, PolicyVersion


T = TypeVar("T")


class Transaction(AbstractContextManager["Transaction"], Protocol):
    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class PrincipalRepository(Protocol):
    def insert(self, principal: Principal) -> None: ...

    def get(self, principal_id: str) -> Principal | None: ...

    def compare_and_set(self, principal: Principal, *, expected_version: int) -> int: ...


class CredentialRepository(Protocol):
    def insert(self, credential: Credential) -> None: ...

    def get(self, credential_id: str) -> Credential | None: ...

    def list_for_principal(self, principal_id: str) -> list[Credential]: ...

    def compare_and_set(self, credential: Credential, *, expected_version: int) -> int: ...


class DelegationRepository(Protocol):
    def insert(self, grant: DelegationGrant) -> None: ...

    def get(self, grant_id: str) -> DelegationGrant | None: ...

    def compare_and_set(self, grant: DelegationGrant, *, expected_version: int) -> int: ...


class TaskRepository(Protocol):
    def insert(self, task: TaskRecord) -> None: ...

    def get(self, task_id: str) -> TaskRecord | None: ...

    def compare_and_set_state(
        self,
        task_id: str,
        *,
        expected_state: TaskState,
        expected_version: int,
        new_state: TaskState,
    ) -> int: ...


class RegistrationRepository(Protocol):
    def insert_agent(self, registration: AgentRegistrationVersion) -> None: ...

    def insert_tool(self, registration: ToolOperationRegistrationVersion) -> None: ...

    def get_agent(self, version_id: str) -> AgentRegistrationVersion | None: ...

    def get_tool(self, version_id: str) -> ToolOperationRegistrationVersion | None: ...

    def compare_and_set_agent(
        self, registration: AgentRegistrationVersion, *, expected_version: int
    ) -> int: ...

    def compare_and_set_tool(
        self, registration: ToolOperationRegistrationVersion, *, expected_version: int
    ) -> int: ...


class ActionRepository(Protocol):
    def insert(self, action: ActionProposal) -> None: ...

    def get(self, action_id: str) -> ActionProposal | None: ...

    def get_by_fingerprint(self, action_fingerprint: str) -> ActionProposal | None: ...

    def compare_and_set_state(
        self,
        action_id: str,
        *,
        expected_state: ActionState,
        expected_version: int,
        new_state: ActionState,
    ) -> int: ...


class DecisionRepository(Protocol):
    def insert(self, decision: DecisionRecord) -> None: ...

    def get(self, decision_id: str) -> DecisionRecord | None: ...

    def get_for_action(self, action_id: str) -> DecisionRecord | None: ...

    def compare_and_set_applicability(
        self,
        decision_id: str,
        *,
        expected: DecisionApplicability,
        new: DecisionApplicability,
        expected_version: int,
    ) -> int: ...


class ApprovalRepository(Protocol):
    def insert(self, approval: ApprovalRecord) -> None: ...

    def get(self, approval_id: str) -> ApprovalRecord | None: ...

    def get_for_action(self, action_id: str) -> ApprovalRecord | None: ...

    def compare_and_set_state(
        self,
        approval_id: str,
        *,
        expected: ApprovalState,
        new: ApprovalState,
        expected_version: int,
    ) -> int: ...


class ExecutionAttemptRepository(Protocol):
    def insert(self, execution: ExecutionAttemptRecord) -> None: ...

    def get(self, execution_attempt_id: str) -> ExecutionAttemptRecord | None: ...

    def get_by_idempotency_key(
        self, principal_id: str, execution_idempotency_key: str
    ) -> ExecutionAttemptRecord | None: ...

    def get_by_scoped_idempotency_key(
        self,
        acting_principal_id: str,
        tenant_id: str,
        environment: str,
        execution_idempotency_key: str,
    ) -> ExecutionAttemptRecord | None: ...

    def compare_and_set_state(
        self,
        execution_attempt_id: str,
        *,
        expected: ExecutionState,
        new: ExecutionState,
        expected_version: int,
    ) -> int: ...

    def claim(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        now_utc: datetime | None = None,
    ) -> int: ...

    def record_fence_registration(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        fencing_epoch: int,
        lease_expires_at: datetime,
    ) -> int: ...

    def record_pre_invocation_outcome(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        new: ExecutionState,
        operation_occurred: bool | None,
        error_reference: str,
        now_utc: datetime | None = None,
    ) -> int: ...

    def record_outcome(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        new: ExecutionState,
        reconciled: bool = False,
        operation_occurred: bool | None = None,
        result_reference: str | None = None,
        error_reference: str | None = None,
        now_utc: datetime | None = None,
    ) -> int: ...


class IdempotencyRepository(Protocol):
    def get(
        self, principal_id: str, tenant_id: str, endpoint: str, key: str
    ) -> IdempotencyRecord | None: ...

    def get_or_create(self, record: IdempotencyRecord) -> IdempotencyRecord: ...

    def get_scoped(self, record: ScopedIdempotencyRecord) -> ScopedIdempotencyRecord | None: ...

    def get_or_create_scoped(self, record: ScopedIdempotencyRecord) -> ScopedIdempotencyRecord: ...


class PolicyRepository(Protocol):
    def insert_version(self, version: PolicyVersion) -> None: ...

    def get_version(self, version_id: str) -> PolicyVersion | None: ...

    def get_active_version(self, tenant_id: str, environment: str) -> PolicyVersion | None: ...

    def activate(
        self,
        *,
        activation_id: str,
        policy_version_id: str,
        tenant_id: str,
        environment: str,
        activated_at: datetime,
        activated_by: str,
    ) -> PolicyActivation: ...

    def insert_authority_policy(self, policy: ApprovalAuthorityPolicy) -> None: ...

    def list_authority_policies(self, tenant_id: str, environment: str) -> list[ApprovalAuthorityPolicy]: ...


class AuditEventRepository(Protocol):
    def append(self, event: AuditEventRecord) -> AuditEventRecord: ...

    def list_stream(self, stream_id: str) -> list[AuditEventRecord]: ...

    def verify_chain(self) -> AuditVerificationResult: ...


class RepositoryBundle(Protocol):
    principals: PrincipalRepository
    credentials: CredentialRepository
    delegations: DelegationRepository
    tasks: TaskRepository
    registrations: RegistrationRepository
    actions: ActionRepository
    decisions: DecisionRepository
    approvals: ApprovalRepository
    executions: ExecutionAttemptRepository
    idempotency: IdempotencyRepository
    policies: PolicyRepository
    audit: AuditEventRepository

    def persist_evaluation(
        self,
        action: ActionProposal,
        decision: DecisionRecord,
        approval: ApprovalRecord | None = None,
        idempotency: IdempotencyRecord | ScopedIdempotencyRecord | None = None,
        audit_events: tuple[AuditEventRecord, ...] = (),
    ) -> None: ...

    def persist_execution_attempt(
        self,
        execution: ExecutionAttemptRecord,
        action: ActionProposal,
        decision: DecisionRecord,
        approval: ApprovalRecord | None = None,
        *,
        now_utc: datetime | None = None,
        audit_events: tuple[AuditEventRecord, ...] = (),
    ) -> None: ...


class EvaluationTransaction(Protocol):
    def persist_evaluation(
        self,
        action: ActionProposal,
        decision: DecisionRecord,
        approval: ApprovalRecord | None = None,
        idempotency: IdempotencyRecord | None = None,
        audit_events: tuple[AuditEventRecord, ...] = (),
    ) -> None: ...


class Database(Protocol):
    def transaction(self, before_commit: Any = None) -> Any: ...

    def close(self) -> None: ...
