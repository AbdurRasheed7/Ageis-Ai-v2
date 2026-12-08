from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from time import monotonic
from typing import Protocol
from uuid import uuid4

from pydantic import Field

from aegisai.application.evaluation import EvaluationService
from aegisai.control.permissions import evaluate_permissions
from aegisai.control.registrations import registration_binding_is_current
from aegisai.domain.entities import ActionProposal, ApprovalRecord, DecisionRecord, ExecutionAttemptRecord
from aegisai.domain.enums import (
    ActionState,
    DecisionApplicability,
    DecisionOutcome,
    ExecutionState,
    PrincipalType,
)
from aegisai.domain.fingerprints import content_hash
from aegisai.domain.registrations import RegistrationBinding
from aegisai.domain.value_objects import DomainModel, PreconditionKind
from aegisai.identity.models import credential_is_active, human_approval_is_eligible
from aegisai.identity.resolution import delegation_allows
from aegisai.storage.errors import (
    IdempotencyConflictError,
    PersistenceError,
    UniqueConstraintError,
)
from aegisai.storage.models import AuditEventRecord
from aegisai.storage.ports import Database

from .document_store import FenceRegistration, MockDocumentStore, ResourceStoreError, ResourceStoreUnavailable


class GatewayClock(Protocol):
    def now_utc(self) -> datetime: ...

    def monotonic(self) -> float: ...


class SystemGatewayClock:
    def now_utc(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return monotonic()


class ExecutionRequest(DomainModel):
    action_id: str = Field(min_length=1)
    decision_id: str = Field(min_length=1)
    approval_id: str | None = None
    expected_fingerprint: str = Field(min_length=1)
    execution_idempotency_key: str = Field(min_length=1)


@dataclass(frozen=True)
class ExecutionResult:
    execution_id: str | None
    execution_attempt_id: str | None
    state: ExecutionState | None
    disposition: str
    operation_occurred: bool | None
    reused_existing_attempt: bool = False
    resulting_version: int | None = None


class ExecutionGateway:
    """Trusted first-increment Gateway for the versioned mock document store."""

    def __init__(
        self,
        database: Database,
        document_store: MockDocumentStore,
        *,
        worker_id: str,
        adapter_id: str = "mock-document-store",
        clock: GatewayClock | None = None,
        lease_seconds: int = 30,
    ) -> None:
        self.database = database
        self.document_store = document_store
        self.worker_id = worker_id
        self.adapter_id = adapter_id
        self.clock = clock or SystemGatewayClock()
        self.lease_seconds = lease_seconds

    def execute(self, request: ExecutionRequest, *, credential_id: str) -> ExecutionResult:
        try:
            now = self._now_utc()
            started_monotonic = self._monotonic()
        except PersistenceError as error:
            return ExecutionResult(None, None, None, str(error), False)
        claim_token = f"claim-{uuid4().hex}"
        try:
            claimed = self._claim(
                request,
                credential_id=credential_id,
                now=now,
                started_monotonic=started_monotonic,
                claim_token=claim_token,
            )
        except (PersistenceError, UniqueConstraintError) as error:
            if isinstance(error, IdempotencyConflictError):
                return ExecutionResult(None, None, None, "IDEMPOTENCY_CONFLICT", False)
            try:
                existing = self._find_existing(request, credential_id=credential_id)
            except PersistenceError:
                existing = None
            if existing is not None:
                return self._existing_result(existing)
            return ExecutionResult(None, None, None, self._error_code(error), None)
        if isinstance(claimed, ExecutionResult):
            return claimed

        try:
            fence = self.document_store.register_fence(
                claimed.action.canonical_action.resource,
                execution_attempt_id=claimed.execution.execution_attempt_id,
                worker_id=self.worker_id,
                invocation_token=claimed.execution.invocation_token,
                fence_token=claim_token,
                lease_expires_at=claimed.execution.lease_expires_at,
            )
        except ResourceStoreUnavailable:
            return self._resolve_pre_invocation(
                claimed.execution.execution_attempt_id,
                error_reference="FENCE_REGISTRATION_UNCERTAIN",
                operation_occurred=None,
                fence_token=claim_token,
            )
        except ResourceStoreError as error:
            return self._resolve_pre_invocation(
                claimed.execution.execution_attempt_id,
                error_reference=f"FENCE_REGISTRATION_FAILED:{error}",
                operation_occurred=False,
                fence_token=claim_token,
            )

        try:
            self._record_fence_and_start(claimed.execution.execution_attempt_id, fence)
        except PersistenceError:
            self._safe_revoke_fence(fence.fence_token)
            return self._resolve_pre_invocation(
                claimed.execution.execution_attempt_id,
                error_reference="PRE_INVOCATION_AUDIT_OR_START_FAILED",
                operation_occurred=None,
                fence_token=fence.fence_token,
            )

        try:
            if self._monotonic() >= claimed.deadline_monotonic:
                return self._resolve_pre_invocation(
                    claimed.execution.execution_attempt_id,
                    error_reference="EXECUTION_DEADLINE_EXPIRED",
                    operation_occurred=False,
                    fence_token=fence.fence_token,
                )
        except PersistenceError:
            return self._resolve_pre_invocation(
                claimed.execution.execution_attempt_id,
                error_reference="EXECUTION_CLOCK_UNRELIABLE",
                operation_occurred=None,
                fence_token=fence.fence_token,
            )

        pre_dispatch_error = self._pre_dispatch_authorization_check(claimed, request)
        if pre_dispatch_error is not None:
            return self._resolve_pre_invocation(
                claimed.execution.execution_attempt_id,
                error_reference=pre_dispatch_error,
                operation_occurred=False,
                fence_token=fence.fence_token,
            )

        try:
            expected_version = self._expected_version(claimed.action)
            content = self._content(claimed.action)
            result = self.document_store.apply_update(
                claimed.action.canonical_action.resource,
                content=content,
                expected_version=expected_version,
                invocation_token=claimed.execution.invocation_token,
                fence_token=fence.fence_token,
                fencing_epoch=fence.fencing_epoch,
                operation=claimed.action.canonical_action.operation,
            )
        except ResourceStoreUnavailable:
            try:
                result = self.document_store.receipt(
                    claimed.execution.invocation_token,
                    identity=claimed.action.canonical_action.resource,
                    operation=claimed.action.canonical_action.operation,
                    expected_version=self._expected_version(claimed.action),
                    requested_content_hash=content_hash(self._content(claimed.action)),
                    fence_token=fence.fence_token,
                    fencing_epoch=fence.fencing_epoch,
                )
            except (ResourceStoreError, ValueError):
                result = None
            if result is None:
                return self._record_outcome(
                    claimed.execution.execution_attempt_id,
                    ExecutionState.OUTCOME_UNKNOWN,
                    operation_occurred=None,
                    error_reference="RESOURCE_OUTCOME_UNAVAILABLE",
                )
        except ResourceStoreError as error:
            return self._record_outcome(
                claimed.execution.execution_attempt_id,
                ExecutionState.FAILED,
                operation_occurred=False,
                error_reference=str(error),
            )

        if result.status == "APPLIED":
            outcome = self._record_outcome(
                claimed.execution.execution_attempt_id,
                ExecutionState.SUCCEEDED,
                operation_occurred=True,
                result_reference=f"document-version:{result.resulting_version}",
            )
        elif result.operation_occurred is False:
            outcome = self._record_outcome(
                claimed.execution.execution_attempt_id,
                ExecutionState.FAILED,
                operation_occurred=False,
                error_reference=result.status,
            )
        else:
            outcome = self._record_outcome(
                claimed.execution.execution_attempt_id,
                ExecutionState.OUTCOME_UNKNOWN,
                operation_occurred=None,
                error_reference=result.status,
            )
        self._safe_revoke_fence(fence.fence_token)
        return outcome

    def recover(self, execution_attempt_id: str) -> ExecutionResult:
        """Resolve a claimed or executing attempt without blind redispatch."""
        try:
            with self.database.transaction() as repositories:
                attempt = repositories.executions.get(execution_attempt_id)
                if attempt is None:
                    return ExecutionResult(None, execution_attempt_id, None, "EXECUTION_ATTEMPT_MISSING", None)
                if attempt.authorization_binding_status != "VERIFIED":
                    return self._historical_result(attempt)
                if attempt.state in {ExecutionState.SUCCEEDED, ExecutionState.FAILED}:
                    return self._existing_result(attempt)
                action = repositories.actions.get(attempt.action_id)
                if action is None:
                    return ExecutionResult(
                        attempt.execution_id,
                        attempt.execution_attempt_id,
                        attempt.state,
                        "RECOVERY_ACTION_UNAVAILABLE",
                        attempt.operation_occurred,
                    )
                repositories.audit.append(
                    self._event(
                        execution_attempt_id,
                        "RECONCILIATION_STARTED",
                        self.worker_id,
                        attempt.subject_principal_id,
                        self._now_utc(),
                        {"execution_attempt_id": execution_attempt_id},
                    )
                )
        except PersistenceError:
            return ExecutionResult(None, execution_attempt_id, None, "PERSISTENCE_UNAVAILABLE", None)

        try:
            self._safe_revoke_fence(attempt.claim_token or "")
            receipt = self.document_store.receipt(
                attempt.invocation_token,
                identity=action.canonical_action.resource,
                operation=action.canonical_action.operation,
                expected_version=self._expected_version(action),
                requested_content_hash=content_hash(self._content(action)),
                fence_token=attempt.claim_token,
                fencing_epoch=attempt.fencing_epoch,
            )
            fence_status = self.document_store.fence_status(attempt.claim_token or "")
        except (ResourceStoreError, ResourceStoreUnavailable, ValueError):
            return self._unknown_attempt(attempt)

        if receipt is not None and receipt.status == "APPLIED":
            return self._record_outcome(
                execution_attempt_id,
                ExecutionState.SUCCEEDED,
                operation_occurred=True,
                result_reference=f"document-version:{receipt.resulting_version}",
                reconciled=True,
            )
        if receipt is not None and receipt.operation_occurred is False:
            return self._record_recovery_failure(attempt, receipt.status)
        if fence_status in {"REVOKED", "EXPIRED"} and receipt is None:
            return self._record_recovery_failure(attempt, "STALE_WORKER_FENCED")
        return self._unknown_attempt(attempt)

    @dataclass(frozen=True)
    class _Claimed:
        action: ActionProposal
        decision: DecisionRecord
        approval: ApprovalRecord | None
        execution: ExecutionAttemptRecord
        deadline_monotonic: float

    def _claim(
        self,
        request: ExecutionRequest,
        *,
        credential_id: str,
        now: datetime,
        claim_token: str,
        started_monotonic: float | None = None,
    ) -> _Claimed | ExecutionResult:
        if started_monotonic is None:
            started_monotonic = self._monotonic()
        deadline: dict[str, float | None] = {"value": None}

        def check_deadline() -> None:
            if deadline["value"] is not None and self._monotonic() >= deadline["value"]:
                raise PersistenceError("EXECUTION_DEADLINE_EXPIRED")

        with self.database.transaction(before_commit=check_deadline) as repositories:
            credential = repositories.credentials.get(credential_id)
            if credential is None:
                return self._reject(repositories, request.action_id, "UNKNOWN_CREDENTIAL")
            principal = repositories.principals.get(credential.principal_id)
            action = repositories.actions.get(request.action_id)
            decision = repositories.decisions.get(request.decision_id)
            if principal is None or not principal.active:
                return self._reject(repositories, request.action_id, "UNKNOWN_PRINCIPAL")
            if action is None or decision is None:
                return self._reject(repositories, request.action_id, "AUTHORIZATION_RECORD_MISSING")
            existing = repositories.executions.get_by_scoped_idempotency_key(
                principal.principal_id,
                action.canonical_action.tenant_id,
                action.canonical_action.environment,
                request.execution_idempotency_key,
            )
            if existing is not None:
                if existing.authorization_binding_status != "VERIFIED":
                    return self._historical_result(existing)
                if (
                    existing.action_id != request.action_id
                    or existing.action_fingerprint != request.expected_fingerprint
                    or existing.decision_id != request.decision_id
                    or existing.approval_id != request.approval_id
                    or existing.acting_principal_id != principal.principal_id
                    or existing.subject_principal_id != action.canonical_action.subject_principal_id
                    or existing.tenant_id != action.canonical_action.tenant_id
                    or existing.environment != action.canonical_action.environment
                    or action.credential_id != credential.credential_id
                ):
                    raise IdempotencyConflictError("execution key references a different action")
                repositories.audit.append(
                    self._event(
                        existing.execution_attempt_id,
                        "EXECUTION_DUPLICATE_REQUEST",
                        action.acting_principal_id,
                        action.canonical_action.subject_principal_id,
                        now,
                        {"execution_attempt_id": existing.execution_attempt_id},
                    )
                )
                return self._existing_result(existing)
            validation_error, approval, tool, binding_hash = self._validate(
                repositories,
                action,
                decision,
                request,
                principal,
                credential,
                now,
            )
            if validation_error is not None:
                return self._reject(repositories, action.action_id, validation_error)

            task = repositories.tasks.get(action.canonical_action.task_id)
            if task is None:
                return self._reject(repositories, action.action_id, "TASK_CONTEXT_INVALID")
            expiry_values = [action.expires_at, decision.expires_at]
            if task.expires_at is not None:
                expiry_values.append(task.expires_at)
            if credential.expires_at is not None:
                expiry_values.append(credential.expires_at)
            if approval is not None:
                expiry_values.append(approval.binding.expires_at)
            remaining_seconds = min((expiry - now).total_seconds() for expiry in expiry_values)
            deadline["value"] = started_monotonic + max(0.0, remaining_seconds)

            if action.state == ActionState.PENDING_APPROVAL:
                repositories.actions.compare_and_set_state(
                    action.action_id,
                    expected_state=ActionState.PENDING_APPROVAL,
                    expected_version=action.row_version,
                    new_state=ActionState.AUTHORIZED,
                )
                action = repositories.actions.get(action.action_id)
                if action is None:
                    return self._reject(repositories, request.action_id, "AUTHORIZATION_RECORD_MISSING")
            lease_expires_at = now + timedelta(seconds=self.lease_seconds)
            execution = ExecutionAttemptRecord(
                execution_id=f"execution-{uuid4().hex}",
                execution_attempt_id=f"attempt-{uuid4().hex}",
                action_id=action.action_id,
                decision_id=decision.decision_id,
                approval_id=approval.approval_id if approval is not None else None,
                subject_principal_id=action.canonical_action.subject_principal_id,
                acting_principal_id=principal.principal_id,
                execution_worker_principal_id=self.worker_id,
                action_fingerprint=action.action_fingerprint,
                execution_idempotency_key=request.execution_idempotency_key,
                invocation_token=f"invocation-{uuid4().hex}",
                state=ExecutionState.NOT_STARTED,
                created_at=now,
                tenant_id=action.canonical_action.tenant_id,
                environment=action.canonical_action.environment,
                adapter_id=tool.adapter_id,
                adapter_capability_version=tool.adapter_capability_version,
                policy_snapshot_hash=decision.policy_snapshot_hash,
                registration_snapshot_hash=decision.registration_snapshot_hash,
                resource_precondition_fingerprint=content_hash(action.canonical_action.resource_preconditions),
                worker_id=self.worker_id,
                claim_token=claim_token,
                claim_state="CLAIMED",
                claimed_at=now,
                lease_expires_at=lease_expires_at,
                audit_stream_id=f"attempt-{uuid4().hex}",
                authorization_binding_status="VERIFIED",
            )
            execution = execution.model_copy(update={"audit_stream_id": execution.execution_attempt_id})
            events = [
                self._event(
                    execution.execution_attempt_id,
                    "EXECUTION_AUTHORIZATION_CHECKED",
                    principal.principal_id,
                    action.canonical_action.subject_principal_id,
                    now,
                    {"action_id": action.action_id, "decision_id": decision.decision_id},
                ),
                self._event(
                    execution.execution_attempt_id,
                    "EXECUTION_ATTEMPT_CREATED",
                    principal.principal_id,
                    action.canonical_action.subject_principal_id,
                    now,
                    {"execution_attempt_id": execution.execution_attempt_id},
                ),
                self._event(
                    execution.execution_attempt_id,
                    "EXECUTION_CLAIMED",
                    principal.principal_id,
                    action.canonical_action.subject_principal_id,
                    now,
                    {"claim_token": claim_token, "lease_expires_at": lease_expires_at.isoformat()},
                ),
            ]
            if approval is not None:
                events.insert(
                    1,
                    self._event(
                        execution.execution_attempt_id,
                        "APPROVAL_VALIDATED",
                        principal.principal_id,
                        action.canonical_action.subject_principal_id,
                        now,
                        {"approval_id": approval.approval_id},
                    ),
                )
            repositories.persist_execution_attempt(
                execution,
                action,
                decision,
                approval,
                now_utc=now,
                audit_events=tuple(events),
            )
            return self._Claimed(action, decision, approval, execution, deadline["value"] or started_monotonic)

    def _validate(
        self,
        repositories,
        action,
        decision,
        request,
        principal,
        credential,
        now,
        *,
        allow_claimed_state: bool = False,
    ):
        if request.expected_fingerprint != action.action_fingerprint:
            return "ACTION_FINGERPRINT_MISMATCH", None, None, None
        if decision.action_id != action.action_id or decision.action_fingerprint != action.action_fingerprint:
            return "ACTION_DECISION_BINDING_MISMATCH", None, None, None
        if action.acting_principal_id != principal.principal_id or action.credential_id != credential.credential_id:
            return "ACTING_PRINCIPAL_BINDING_MISMATCH", None, None, None
        if not credential_is_active(credential, now):
            return "CREDENTIAL_NOT_ACTIVE", None, None, None
        task = repositories.tasks.get(action.canonical_action.task_id)
        subject = repositories.principals.get(action.canonical_action.subject_principal_id)
        if task is None or subject is None or not subject.active:
            return "SUBJECT_OR_TASK_UNAVAILABLE", None, None, None
        if (
            task.state.value != "ACTIVE"
            or (task.expires_at is not None and now >= task.expires_at)
            or task.tenant_id != principal.tenant_id
            or task.environment != principal.environment
        ):
            return "TASK_CONTEXT_INVALID", None, None, None
        if action.canonical_action.tenant_id != principal.tenant_id or action.canonical_action.environment != principal.environment:
            return "TENANT_OR_ENVIRONMENT_MISMATCH", None, None, None
        agent = repositories.registrations.get_agent(action.canonical_action.agent_registration_version_id)
        tool = repositories.registrations.get_tool(action.canonical_action.tool_operation_registration_version_id)
        if agent is None or tool is None or tool.adapter_id != self.adapter_id:
            return "REGISTRATION_OR_ADAPTER_INVALID", None, None, None
        if not registration_binding_is_current(
            agent,
            tool,
            tool_operation_registration_version_id=action.canonical_action.tool_operation_registration_version_id,
            now=now,
        ):
            return "REGISTRATION_REVOKED", None, None, None
        if tool.operation != action.canonical_action.operation or task.agent_registration_version_id != agent.version_id:
            return "REGISTRATION_BINDING_MISMATCH", None, None, None
        if tool.operation != "update_document":
            return "REGISTRATION_OPERATION_UNSUPPORTED", None, None, None
        permissions = evaluate_permissions(principal, credential, tool.operation_security_profile)
        if not permissions.allowed:
            return permissions.reason_code, None, None, None
        registration_hash = RegistrationBinding(
            agent_registration_version_id=agent.version_id,
            agent_registration_hash=agent.content_hash,
            tool_operation_registration_version_id=tool.version_id,
            tool_operation_registration_hash=tool.content_hash,
            adapter_capability_version=tool.adapter_capability_version,
        ).snapshot_hash
        if decision.registration_snapshot_hash != registration_hash:
            return "REGISTRATION_SNAPSHOT_STALE", None, None, None
        policy = repositories.policies.get_active_version(principal.tenant_id, principal.environment)
        if policy is None or decision.policy_snapshot_hash != policy.content_hash:
            return "POLICY_SNAPSHOT_STALE", None, None, None
        grant = None
        if principal.principal_id != subject.principal_id:
            if action.delegation_grant_id is None:
                return "DELEGATION_REQUIRED", None, None, None
            grant = repositories.delegations.get(action.delegation_grant_id)
            if grant is None or not delegation_allows(
                grant,
                subject_principal_id=subject.principal_id,
                acting_principal_id=principal.principal_id,
                tenant_id=task.tenant_id,
                environment=task.environment,
                task_id=task.task_id,
                operation=action.canonical_action.operation,
                resource=action.canonical_action.resource,
                now=now,
            ):
                return "DELEGATION_INVALID", None, None, None
        authority = self._current_authority(repositories, action, tool.tool_id, now)
        binding_hash = EvaluationService._authorization_binding_hash(
            principal_id=principal.principal_id,
            principal_version=principal.row_version,
            credential_id=credential.credential_id,
            credential_version=credential.row_version,
            subject_id=subject.principal_id,
            subject_version=subject.row_version,
            task_id=task.task_id,
            task_version=task.row_version,
            delegation_id=action.delegation_grant_id,
            delegation_version=grant.row_version if grant is not None else None,
            agent_id=agent.version_id,
            agent_version=agent.row_version,
            tool_id=tool.version_id,
            tool_version=tool.row_version,
            policy_snapshot_hash=policy.content_hash,
            authority_policy_version_id=authority.authority_policy_version_id if authority else None,
            resource_precondition_hash=content_hash(action.canonical_action.resource_preconditions),
        )
        if action.authorization_binding_hash != binding_hash or decision.authorization_binding_hash != binding_hash:
            return "AUTHORIZATION_BINDING_STALE", None, None, None
        if now >= action.expires_at or now >= decision.expires_at:
            return "DECISION_STALE", None, None, None
        if decision.applicability != DecisionApplicability.APPLICABLE and not (
            allow_claimed_state and decision.applicability == DecisionApplicability.CONSUMED
        ):
            return "DECISION_STALE", None, None, None
        if action.state not in {ActionState.AUTHORIZED, ActionState.PENDING_APPROVAL} and not (
            allow_claimed_state and action.state == ActionState.EXECUTING
        ):
            return "ACTION_NOT_EXECUTABLE", None, None, None
        if decision.outcome == DecisionOutcome.REQUIRE_APPROVAL and action.state not in {
            ActionState.AUTHORIZED,
            ActionState.PENDING_APPROVAL,
        } and not (allow_claimed_state and action.state == ActionState.EXECUTING):
            return "APPROVAL_STATE_INCONSISTENT", None, None, None
        if decision.outcome == DecisionOutcome.ALLOW and action.state != ActionState.AUTHORIZED and not (
            allow_claimed_state and action.state == ActionState.EXECUTING
        ):
            return "ACTION_DECISION_STATE_INCONSISTENT", None, None, None
        approval = None
        if decision.outcome == DecisionOutcome.REQUIRE_APPROVAL:
            if request.approval_id is None:
                return "APPROVAL_REQUIRED", None, None, None
            approval = repositories.approvals.get(request.approval_id)
            if approval is None or approval.state.value != "APPROVED":
                return "APPROVAL_INVALID", None, None, None
            if authority is None or approval.authority_policy_version_id != authority.authority_policy_version_id:
                return "APPROVAL_AUTHORITY_STALE", None, None, None
            if not authority.is_valid_configuration():
                return "APPROVAL_AUTHORITY_INVALID", None, None, None
            if approval.binding.action_id != action.action_id or approval.binding.action_fingerprint != action.action_fingerprint:
                return "APPROVAL_BINDING_MISMATCH", None, None, None
            if approval.binding.subject_principal_id != subject.principal_id or approval.binding.policy_snapshot_hash != policy.content_hash:
                return "APPROVAL_CONTEXT_STALE", None, None, None
            if now >= approval.binding.expires_at:
                return "APPROVAL_EXPIRED", None, None, None
            approver = repositories.principals.get(approval.approver_principal_id or "")
            if (
                approver is None
                or not approver.active
                or approval.approver_principal_type != PrincipalType.HUMAN.value
                or approver.principal_type != PrincipalType.HUMAN
                or approver.principal_type not in authority.eligible_principal_types
            ):
                return "APPROVAL_NOT_HUMAN", None, None, None
            if approver.principal_id in {principal.principal_id, subject.principal_id, self.worker_id}:
                return "SELF_APPROVAL", None, None, None
            eligible_credential = next(
                (
                    approver_credential
                    for approver_credential in repositories.credentials.list_for_principal(approver.principal_id)
                    if approver_credential.credential_type.value in authority.eligible_credential_types
                    and human_approval_is_eligible(
                        approver,
                        approver_credential,
                        subject_principal_id=subject.principal_id,
                        proposer_principal_id=principal.principal_id,
                        execution_worker_principal_id=self.worker_id,
                        now=now,
                        required_assurance_level=authority.minimum_assurance_level,
                        required_roles=authority.required_roles,
                        required_scopes=authority.required_scopes,
                    )
                ),
                None,
            )
            if eligible_credential is None:
                return "APPROVAL_NOT_ELIGIBLE", None, None, None
        elif request.approval_id is not None:
            return "APPROVAL_INCONSISTENT", None, None, None
        try:
            self.document_store.validate_identity(action.canonical_action.resource)
            resource_tenant, resource_environment = self.document_store.identity_context(
                action.canonical_action.resource
            )
            if (resource_tenant, resource_environment) != (
                action.canonical_action.tenant_id,
                action.canonical_action.environment,
            ):
                return "RESOURCE_CONTEXT_MISMATCH", None, None, None
            expected = self._expected_version(action)
            self._content(action)
        except (ResourceStoreError, ValueError) as error:
            return f"RESOURCE_PRECONDITION_INVALID:{error}", None, None, None
        if expected < 0:
            return "RESOURCE_PRECONDITION_INVALID", None, None, None
        return None, approval, tool, binding_hash

    def _pre_dispatch_authorization_check(
        self,
        claimed: _Claimed,
        request: ExecutionRequest,
    ) -> str | None:
        try:
            with self.database.transaction() as repositories:
                action = repositories.actions.get(claimed.action.action_id)
                decision = repositories.decisions.get(claimed.decision.decision_id)
                credential = repositories.credentials.get(claimed.action.credential_id or "")
                if action is None or decision is None or credential is None:
                    return "PRE_DISPATCH_AUTHORIZATION_UNAVAILABLE"
                principal = repositories.principals.get(credential.principal_id)
                if principal is None:
                    return "PRE_DISPATCH_AUTHORIZATION_UNAVAILABLE"
                error, _, _, _ = self._validate(
                    repositories,
                    action,
                    decision,
                    request,
                    principal,
                    credential,
                    self._now_utc(),
                    allow_claimed_state=True,
                )
                return error
        except PersistenceError:
            return "PRE_DISPATCH_AUTHORIZATION_UNAVAILABLE"

    @staticmethod
    def _current_authority(repositories, action, tool_id, now):
        values = [
            policy
            for policy in repositories.policies.list_authority_policies(
                action.canonical_action.tenant_id, action.canonical_action.environment
            )
            if policy.applies_to(
                tenant_id=action.canonical_action.tenant_id,
                environment=action.canonical_action.environment,
                tool_id=tool_id,
                operation=action.canonical_action.operation,
                resource_kind=action.canonical_action.resource.kind,
                resource_id=action.canonical_action.resource.canonical_id,
            )
            and (policy.effective_from is None or now >= policy.effective_from)
            and (policy.effective_until is None or now < policy.effective_until)
        ]
        return values[0] if len(values) == 1 else None

    def _record_fence_and_start(self, execution_attempt_id: str, fence: FenceRegistration) -> None:
        with self.database.transaction() as repositories:
            attempt = repositories.executions.get(execution_attempt_id)
            if attempt is None:
                raise PersistenceError("execution attempt disappeared")
            version = repositories.executions.record_fence_registration(
                execution_attempt_id,
                expected_version=attempt.row_version,
                fencing_epoch=fence.fencing_epoch,
                lease_expires_at=fence.lease_expires_at,
            )
            repositories.executions.claim(
                execution_attempt_id,
                expected_version=version,
                now_utc=self._now_utc(),
            )
            repositories.audit.append(
                self._event(
                    execution_attempt_id,
                    "EXECUTION_FENCE_ARMED",
                    self.worker_id,
                    None,
                    self._now_utc(),
                    {"fencing_epoch": fence.fencing_epoch},
                )
            )
            repositories.audit.append(
                self._event(
                    execution_attempt_id,
                    "EXECUTION_STARTED",
                    self.worker_id,
                    None,
                    self._now_utc(),
                    {"execution_attempt_id": execution_attempt_id},
                )
            )

    def _resolve_pre_invocation(
        self,
        execution_attempt_id: str,
        *,
        error_reference: str,
        operation_occurred: bool | None,
        fence_token: str,
    ) -> ExecutionResult:
        try:
            self.document_store.revoke_fence(fence_token)
        except ResourceStoreUnavailable:
            operation_occurred = None
        return self._record_pre_invocation_outcome(
            execution_attempt_id,
            operation_occurred=operation_occurred,
            error_reference=error_reference,
        )

    def _safe_revoke_fence(self, fence_token: str) -> bool | None:
        try:
            return self.document_store.revoke_fence(fence_token)
        except ResourceStoreUnavailable:
            return None

    def _record_pre_invocation_outcome(
        self,
        execution_attempt_id: str,
        *,
        operation_occurred: bool | None,
        error_reference: str,
    ) -> ExecutionResult:
        state = ExecutionState.FAILED if operation_occurred is False else ExecutionState.OUTCOME_UNKNOWN
        try:
            with self.database.transaction() as repositories:
                attempt = repositories.executions.get(execution_attempt_id)
                if attempt is None:
                    return ExecutionResult(None, None, None, "EXECUTION_ATTEMPT_MISSING", operation_occurred)
                if attempt.state == ExecutionState.EXECUTING:
                    repositories.executions.record_outcome(
                        execution_attempt_id,
                        expected_version=attempt.row_version,
                        new=state,
                        operation_occurred=operation_occurred,
                        error_reference=error_reference,
                        now_utc=self._now_utc(),
                    )
                elif attempt.state == ExecutionState.OUTCOME_UNKNOWN:
                    repositories.executions.record_outcome(
                        execution_attempt_id,
                        expected_version=attempt.row_version,
                        new=ExecutionState.OUTCOME_UNKNOWN,
                        operation_occurred=None,
                        error_reference=error_reference,
                        reconciled=True,
                        now_utc=self._now_utc(),
                    )
                else:
                    repositories.executions.record_pre_invocation_outcome(
                        execution_attempt_id,
                        expected_version=attempt.row_version,
                        new=state,
                        operation_occurred=operation_occurred,
                        error_reference=error_reference,
                        now_utc=self._now_utc(),
                    )
                repositories.audit.append(
                    self._event(
                        execution_attempt_id,
                        "EXECUTION_FAILED" if state == ExecutionState.FAILED else "EXECUTION_OUTCOME_UNKNOWN",
                        self.worker_id,
                        None,
                        self._now_utc(),
                        {"error": error_reference},
                    )
                )
            return ExecutionResult(attempt.execution_id, execution_attempt_id, state, error_reference, operation_occurred)
        except PersistenceError:
            return ExecutionResult(None, execution_attempt_id, None, "PERSISTENCE_UNAVAILABLE", None)

    def _record_outcome(
        self,
        execution_attempt_id: str,
        state: ExecutionState,
        *,
        operation_occurred: bool | None,
        result_reference: str | None = None,
        error_reference: str | None = None,
        reconciled: bool = False,
    ) -> ExecutionResult:
        try:
            with self.database.transaction() as repositories:
                attempt = repositories.executions.get(execution_attempt_id)
                if attempt is None:
                    return ExecutionResult(None, execution_attempt_id, None, "EXECUTION_ATTEMPT_MISSING", operation_occurred)
                repositories.executions.record_outcome(
                    execution_attempt_id,
                    expected_version=attempt.row_version,
                    new=state,
                    operation_occurred=operation_occurred,
                    result_reference=result_reference,
                    error_reference=error_reference,
                    reconciled=reconciled,
                    now_utc=self._now_utc(),
                )
                if reconciled:
                    repositories.audit.append(
                        self._event(
                            execution_attempt_id,
                            "RECONCILIATION_COMPLETED",
                            self.worker_id,
                            attempt.subject_principal_id,
                            self._now_utc(),
                            {"state": state.value},
                        )
                    )
                repositories.audit.append(
                    self._event(
                        execution_attempt_id,
                        {
                            ExecutionState.SUCCEEDED: "EXECUTION_SUCCEEDED",
                            ExecutionState.FAILED: "EXECUTION_FAILED",
                            ExecutionState.OUTCOME_UNKNOWN: "EXECUTION_OUTCOME_UNKNOWN",
                        }[state],
                        self.worker_id,
                        None,
                        self._now_utc(),
                        {"result": result_reference, "error": error_reference},
                    )
                )
            return ExecutionResult(attempt.execution_id, execution_attempt_id, state, "EXECUTION_" + state.value, operation_occurred)
        except PersistenceError:
            return ExecutionResult(None, execution_attempt_id, None, "PERSISTENCE_UNAVAILABLE", None)

    def _record_recovery_failure(self, attempt: ExecutionAttemptRecord, reason: str) -> ExecutionResult:
        if attempt.state == ExecutionState.NOT_STARTED:
            return self._record_pre_invocation_outcome(
                attempt.execution_attempt_id,
                operation_occurred=False,
                error_reference=reason,
            )
        return self._record_outcome(
            attempt.execution_attempt_id,
            ExecutionState.FAILED,
            operation_occurred=False,
            error_reference=reason,
            reconciled=True,
        )

    def _unknown_attempt(self, attempt: ExecutionAttemptRecord) -> ExecutionResult:
        if attempt.state == ExecutionState.NOT_STARTED:
            return self._record_pre_invocation_outcome(
                attempt.execution_attempt_id,
                operation_occurred=None,
                error_reference="RECOVERY_OUTCOME_UNAVAILABLE",
            )
        return self._record_outcome(
            attempt.execution_attempt_id,
            ExecutionState.OUTCOME_UNKNOWN,
            operation_occurred=None,
            error_reference="RECOVERY_OUTCOME_UNAVAILABLE",
            reconciled=attempt.state == ExecutionState.OUTCOME_UNKNOWN,
        )

    def _find_existing(self, request: ExecutionRequest, *, credential_id: str) -> ExecutionAttemptRecord | None:
        with self.database.transaction() as repositories:
            credential = repositories.credentials.get(credential_id)
            action = repositories.actions.get(request.action_id)
            if credential is None or action is None:
                return None
            return repositories.executions.get_by_scoped_idempotency_key(
                credential.principal_id,
                action.canonical_action.tenant_id,
                action.canonical_action.environment,
                request.execution_idempotency_key,
            )

    @staticmethod
    def _existing_result(execution: ExecutionAttemptRecord) -> ExecutionResult:
        return ExecutionResult(
            execution.execution_id,
            execution.execution_attempt_id,
            execution.state,
            "EXECUTION_EXISTING",
            execution.operation_occurred,
            reused_existing_attempt=True,
        )

    @staticmethod
    def _historical_result(execution: ExecutionAttemptRecord) -> ExecutionResult:
        return ExecutionResult(
            execution.execution_id,
            execution.execution_attempt_id,
            None,
            "HISTORICAL_UNVERIFIED",
            None,
            reused_existing_attempt=True,
        )

    def _reject(self, repositories, action_id: str, reason: str) -> ExecutionResult:
        repositories.audit.append(
            self._event(
                action_id,
                "EXECUTION_AUTHORIZATION_REJECTED",
                None,
                None,
                self._now_utc(),
                {"reason": reason},
            )
        )
        return ExecutionResult(None, None, None, reason, False)

    @staticmethod
    def _event(stream_id, event_type, actor, subject, occurred_at, payload):
        return AuditEventRecord(
            event_id=f"event-{uuid4().hex}",
            stream_id=stream_id,
            event_type=event_type,
            actor_principal_id=actor,
            subject_principal_id=subject,
            occurred_at=occurred_at,
            payload=payload,
            event_hash="pending",
        )

    @staticmethod
    def _expected_version(action: ActionProposal) -> int:
        matches = [
            precondition.expected_value
            for precondition in action.canonical_action.resource_preconditions
            if precondition.kind == PreconditionKind.VERSION
        ]
        if len(matches) != 1:
            raise ValueError("exactly one VERSION precondition is required")
        return int(matches[0])

    @staticmethod
    def _content(action: ActionProposal) -> dict[str, object]:
        content = action.canonical_action.arguments.get("content")
        if not isinstance(content, dict):
            raise ValueError("document update requires a content object")
        return content

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None):
            raise PersistenceError("Gateway clock must provide UTC")
        return value

    def _now_utc(self) -> datetime:
        return self._utc(self.clock.now_utc())

    def _monotonic(self) -> float:
        value = float(self.clock.monotonic())
        if not isfinite(value):
            raise PersistenceError("EXECUTION_CLOCK_UNRELIABLE")
        return value

    @staticmethod
    def _error_code(error: Exception) -> str:
        if isinstance(error, IdempotencyConflictError):
            return "IDEMPOTENCY_CONFLICT"
        return "EXECUTION_PERSISTENCE_FAILED"
