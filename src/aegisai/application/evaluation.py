from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Protocol, cast
from uuid import uuid4

from aegisai.control.decisions import synthesize_decision
from aegisai.control.intent import IntentEvaluation, IntentMatch
from aegisai.control.permissions import evaluate_permissions
from aegisai.control.registrations import registration_binding_is_current
from aegisai.control.risk import RiskDisposition, RiskEvaluation, neutral_risk
from aegisai.domain.entities import ActionProposal, ApprovalRecord, DecisionRecord, TaskRecord
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    DecisionApplicability,
    DecisionOutcome,
    TaskState,
)
from aegisai.domain.fingerprints import action_fingerprint, content_hash, evaluation_request_hash
from aegisai.domain.policies import PolicyEvaluationContext, PolicyEvaluationResult, PolicyVersion
from aegisai.domain.registrations import (
    AgentRegistrationVersion,
    RegistrationBinding,
    ToolOperationRegistrationVersion,
)
from aegisai.domain.value_objects import ApprovalBinding, CanonicalAction, OperationSecurityProfile
from aegisai.identity.models import Principal, credential_is_active
from aegisai.identity.resolution import delegation_allows
from aegisai.storage.errors import (
    ActionFingerprintCollisionError,
    EvaluationCommitExpiredError,
    EvaluationClockInconsistentError,
    InvalidPersistedRecordError,
    IdempotencyConflictError,
    PersistenceError,
)
from aegisai.storage.models import AuditEventRecord, ScopedIdempotencyRecord
from aegisai.storage.ports import Database, RepositoryBundle

from .contracts import EvaluationRequest, EvaluationResult, TrustedIdempotencyScope


class TrustedClock(Protocol):
    def now_utc(self) -> datetime: ...

    def monotonic(self) -> float: ...


class SystemTrustedClock:
    def now_utc(self) -> datetime:
        return datetime.now(timezone.utc)

    def monotonic(self) -> float:
        return monotonic()


IntentVerifier = Callable[[TaskRecord, CanonicalAction], IntentEvaluation]
RiskEvaluator = Callable[[TaskRecord, CanonicalAction], RiskEvaluation]


class EvaluationService:
    """Durable Stage 2 evaluation and authorization orchestration.

    This service produces authorization records only. It never invokes an adapter
    or bypasses the future trusted Action Gateway.
    """

    endpoint = "/actions/evaluate"
    max_decision_ttl_seconds = 300

    def __init__(
        self,
        database: Database,
        *,
        clock: TrustedClock | None = None,
        intent_verifier: IntentVerifier | None = None,
        risk_evaluator: RiskEvaluator | None = None,
    ) -> None:
        self.database = database
        self.clock = clock or SystemTrustedClock()
        self.intent_verifier = intent_verifier
        self.risk_evaluator = risk_evaluator

    def evaluate(self, request: EvaluationRequest) -> EvaluationResult:
        started_at = self._utc(self.clock.now_utc())
        started_monotonic = self.clock.monotonic()
        commit_state: dict[str, object] = {}
        try:
            with self.database.transaction(
                before_commit=lambda: self._assert_commit_deadline(
                    started_at=started_at,
                    started_monotonic=started_monotonic,
                    effective_expiry=cast(datetime | None, commit_state.get("effective_expiry")),
                    should_check=commit_state.get("should_check") is True,
                )
            ) as repositories:
                return self._evaluate_transaction(
                    repositories,
                    request,
                    started_at=started_at,
                    started_monotonic=started_monotonic,
                    commit_state=commit_state,
                )
        except EvaluationCommitExpiredError:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="EVALUATION_EXPIRED",
                request_hash=self._request_hash(request),
                action_fingerprint="sha256:unavailable",
            )
        except EvaluationClockInconsistentError:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="CLOCK_INCONSISTENT",
                request_hash=self._request_hash(request),
                action_fingerprint="sha256:unavailable",
            )
        except InvalidPersistedRecordError:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="EXPIRY_VALIDATION_UNAVAILABLE",
                request_hash=self._request_hash(request),
                action_fingerprint="sha256:unavailable",
            )
        except ActionFingerprintCollisionError:
            return self._classify_collision(request, started_at=started_at)

    def _evaluate_transaction(
        self,
        repositories: RepositoryBundle,
        request: EvaluationRequest,
        *,
        started_at: datetime,
        started_monotonic: float,
        commit_state: dict[str, object] | None = None,
    ) -> EvaluationResult:
        credential = repositories.credentials.get(request.credential_id)
        request_hash = self._request_hash(request)
        if credential is None:
            return self._unpersisted(request, request_hash, "UNKNOWN_CREDENTIAL", DecisionOutcome.DENY)
        principal = repositories.principals.get(credential.principal_id)
        if principal is None or not principal.active:
            return self._unpersisted(request, request_hash, "UNKNOWN_PRINCIPAL", DecisionOutcome.DENY)

        task = repositories.tasks.get(request.task_id)
        if task is None:
            return self._unpersisted(request, request_hash, "UNKNOWN_TASK", DecisionOutcome.DENY)
        if request.subject_principal_id is not None and request.subject_principal_id != task.subject_principal_id:
            return self._unpersisted(request, request_hash, "SUBJECT_MISMATCH", DecisionOutcome.DENY)
        if task.tenant_id != principal.tenant_id or task.environment != principal.environment:
            return self._unpersisted(request, request_hash, "TENANT_OR_ENVIRONMENT_MISMATCH", DecisionOutcome.DENY)
        request_hash = self._request_hash(
            request,
            acting_principal_id=principal.principal_id,
            subject_principal_id=task.subject_principal_id,
            tenant_id=task.tenant_id,
            environment=task.environment,
        )

        agent = repositories.registrations.get_agent(request.agent_registration_version_id)
        tool = repositories.registrations.get_tool(request.tool_operation_registration_version_id)
        if agent is None or tool is None:
            return self._unpersisted(request, request_hash, "REGISTRATION_UNKNOWN", DecisionOutcome.DENY)
        if tool.operation != request.operation or not registration_binding_is_current(
            agent,
            tool,
            tool_operation_registration_version_id=request.tool_operation_registration_version_id,
            now=started_at,
        ):
            return self._unpersisted(request, request_hash, "REGISTRATION_REVOKED", DecisionOutcome.DENY)
        if task.agent_registration_version_id != request.agent_registration_version_id:
            return self._unpersisted(
                request, request_hash, "TASK_AGENT_REGISTRATION_MISMATCH", DecisionOutcome.DENY
            )

        profile = tool.operation_security_profile
        precondition_error = self._validate_resource_preconditions(profile, request)
        if precondition_error is not None:
            return self._unpersisted(request, request_hash, precondition_error, DecisionOutcome.DEFER)
        effective_expiry = self._effective_expiry(
            started_at,
            profile.decision_ttl_seconds,
            request.requested_expires_at,
            task.expires_at,
            credential.expires_at,
        )
        if commit_state is not None:
            commit_state["effective_expiry"] = effective_expiry
        requested_expired_at_start = (
            request.requested_expires_at is not None and request.requested_expires_at <= started_at
        )
        authority_expired_at_start = (
            task.state != TaskState.ACTIVE
            or (task.expires_at is not None and started_at >= task.expires_at)
            or not credential_is_active(credential, started_at)
        )
        if requested_expired_at_start:
            return self._unpersisted(
                request, request_hash, "REQUESTED_EXPIRY_ALREADY_EXPIRED", DecisionOutcome.DENY
            )
        if authority_expired_at_start:
            return self._unpersisted(request, request_hash, "AUTHORITY_ALREADY_EXPIRED", DecisionOutcome.DENY)

        subject = repositories.principals.get(task.subject_principal_id)
        if subject is None or not subject.active:
            return self._unpersisted(request, request_hash, "UNKNOWN_SUBJECT", DecisionOutcome.DENY)
        grant = None
        if principal.principal_id != subject.principal_id:
            if request.delegation_grant_id is None:
                return self._unpersisted(request, request_hash, "DELEGATION_REQUIRED", DecisionOutcome.DENY)
            grant = repositories.delegations.get(request.delegation_grant_id)
            if grant is None or not delegation_allows(
                grant,
                subject_principal_id=subject.principal_id,
                acting_principal_id=principal.principal_id,
                tenant_id=task.tenant_id,
                environment=task.environment,
                task_id=task.task_id,
                operation=request.operation,
                resource=request.resource,
                now=started_at,
            ):
                return self._unpersisted(request, request_hash, "DELEGATION_DENIED", DecisionOutcome.DENY)

        policy_version = repositories.policies.get_active_version(task.tenant_id, task.environment)
        policy_snapshot_hash = policy_version.content_hash if policy_version is not None else "unresolved-policy"
        authority = self._authority_policy(
            repositories,
            task.tenant_id,
            task.environment,
            tool.tool_id,
            tool.operation,
            request.resource.kind,
            request.resource.canonical_id,
            started_at,
        )
        binding_hash = self._authorization_binding_hash(
            principal_id=principal.principal_id,
            principal_version=principal.row_version,
            credential_id=credential.credential_id,
            credential_version=credential.row_version,
            subject_id=subject.principal_id,
            subject_version=subject.row_version,
            task_id=task.task_id,
            task_version=task.row_version,
            delegation_id=request.delegation_grant_id,
            delegation_version=(grant.row_version if request.delegation_grant_id and grant is not None else None),
            agent_id=agent.version_id,
            agent_version=agent.row_version,
            tool_id=tool.version_id,
            tool_version=tool.row_version,
            policy_snapshot_hash=policy_snapshot_hash,
            authority_policy_version_id=(authority.authority_policy_version_id if authority else None),
            resource_precondition_hash=content_hash(request.resource_preconditions),
        )

        canonical_action = CanonicalAction(
            subject_principal_id=subject.principal_id,
            tenant_id=task.tenant_id,
            environment=task.environment,
            task_id=task.task_id,
            agent_registration_version_id=agent.version_id,
            tool_operation_registration_version_id=tool.version_id,
            operation=request.operation,
            resource=request.resource,
            arguments=request.arguments,
            resource_preconditions=request.resource_preconditions,
            declared_intent=request.declared_intent,
        )
        fingerprint = action_fingerprint(canonical_action)
        scope = TrustedIdempotencyScope(
            acting_principal_id=principal.principal_id,
            subject_principal_id=subject.principal_id,
            tenant_id=task.tenant_id,
            environment=task.environment,
            task_id=task.task_id,
            operation=request.operation,
            endpoint=request.endpoint,
            idempotency_key=request.idempotency_key,
        )
        idempotency_candidate = ScopedIdempotencyRecord(
            acting_principal_id=scope.acting_principal_id,
            subject_principal_id=scope.subject_principal_id,
            tenant_id=scope.tenant_id,
            environment=scope.environment,
            task_id=scope.task_id,
            operation=scope.operation,
            endpoint=scope.endpoint,
            key=scope.idempotency_key,
            request_hash=request_hash,
            result_type="action",
            result_id="candidate",
            created_at=started_at,
            expires_at=effective_expiry,
        )
        existing = repositories.idempotency.get_scoped(idempotency_candidate)
        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyConflictError("idempotency key reused with a different request")
            return self._reuse_or_stale(
                repositories,
                existing,
                canonical_action=canonical_action,
                fingerprint=fingerprint,
                policy_snapshot_hash=policy_snapshot_hash,
                registration_snapshot_hash=self._registration_hash(agent, tool),
                authorization_binding_hash=binding_hash,
                request_hash=request_hash,
                now=started_at,
                approval_authority=authority,
                replay_started_at=started_at,
                replay_started_monotonic=started_monotonic,
            )

        policy_result = (
            self._policy_result(repositories, policy_version, principal, agent, tool, canonical_action)
            if policy_version is not None
            else self._deferred_policy_result("POLICY_UNRESOLVED")
        )
        permission_result = evaluate_permissions(principal, credential, profile)
        if profile.requires_intent_verification:
            intent = (
                self.intent_verifier(task, canonical_action)
                if self.intent_verifier is not None
                else IntentEvaluation(match=IntentMatch.NOT_EVALUATED, verifier_version="none-v1")
            )
        else:
            intent = IntentEvaluation(match=IntentMatch.MATCH, verifier_version="not-required-v1")
        if profile.requires_risk_evaluation:
            risk = self.risk_evaluator(task, canonical_action) if self.risk_evaluator else RiskEvaluation(
                disposition=RiskDisposition.DEFER,
                evaluator_version="none-v1",
                uncertainties=("risk evaluator unavailable",),
            )
        else:
            risk = neutral_risk()

        approval_available = authority is not None and authority.is_valid_configuration()
        synthesis = synthesize_decision(
            policy=policy_result,
            permissions_allowed=permission_result.allowed,
            permission_reason=permission_result.reason_code,
            intent=intent,
            risk=risk,
            profile=profile,
            approval_available=approval_available,
        )
        if requested_expired_at_start:
            synthesis = synthesis.__class__(DecisionOutcome.DENY, "REQUESTED_EXPIRY_ALREADY_EXPIRED")
        elif authority_expired_at_start:
            synthesis = synthesis.__class__(DecisionOutcome.DENY, "AUTHORITY_ALREADY_EXPIRED")
        else:
            synthesis = self._final_expiry_synthesis(
                synthesis,
                started_at=started_at,
                effective_expiry=effective_expiry,
                started_monotonic=started_monotonic,
            )

        registration_hash = self._registration_hash(agent, tool)
        action_state = {
            DecisionOutcome.ALLOW: ActionState.AUTHORIZED,
            DecisionOutcome.DENY: ActionState.DENIED,
            DecisionOutcome.REQUIRE_APPROVAL: ActionState.PENDING_APPROVAL,
            DecisionOutcome.DEFER: ActionState.DEFERRED,
        }[synthesis.outcome]
        action = ActionProposal(
            action_id=self._new_id("action"),
            request_id=request.request_id,
            canonical_action=canonical_action,
            action_fingerprint=fingerprint,
            state=action_state,
            created_at=started_at,
            expires_at=effective_expiry,
            evaluation_started_at_utc=started_at,
            effective_expiry_utc=effective_expiry,
            authorization_binding_hash=binding_hash,
            acting_principal_id=principal.principal_id,
            credential_id=credential.credential_id,
            delegation_grant_id=request.delegation_grant_id,
        )
        decision = DecisionRecord(
            decision_id=self._new_id("decision"),
            action_id=action.action_id,
            action_fingerprint=fingerprint,
            outcome=synthesis.outcome,
            applicability=(
                DecisionApplicability.APPLICABLE
                if synthesis.outcome in {DecisionOutcome.ALLOW, DecisionOutcome.REQUIRE_APPROVAL}
                else DecisionApplicability.CREATED
            ),
            disposition=synthesis.disposition,
            policy_snapshot_hash=policy_snapshot_hash,
            registration_snapshot_hash=registration_hash,
            created_at=started_at,
            expires_at=effective_expiry,
            evaluation_started_at_utc=started_at,
            effective_expiry_utc=effective_expiry,
            authorization_binding_hash=binding_hash,
        )
        approval = None
        if synthesis.outcome == DecisionOutcome.REQUIRE_APPROVAL and authority is not None:
            approval = ApprovalRecord(
                approval_id=self._new_id("approval"),
                binding=ApprovalBinding(
                    action_id=action.action_id,
                    action_fingerprint=fingerprint,
                    subject_principal_id=subject.principal_id,
                    policy_snapshot_hash=decision.policy_snapshot_hash,
                    authority_policy_version_id=authority.authority_policy_version_id,
                    expires_at=effective_expiry,
                ),
                authority_policy_version_id=authority.authority_policy_version_id,
                created_at=started_at,
            )
        idempotency = idempotency_candidate.model_copy(update={"result_id": action.action_id})
        audit = self._audit_event(action, decision, principal.principal_id, subject.principal_id, started_at)
        if commit_state is not None:
            commit_state["should_check"] = True
        repositories.persist_evaluation(action, decision, approval, idempotency, (audit,))
        return EvaluationResult(
            outcome=decision.outcome,
            disposition=decision.disposition,
            action=action,
            decision=decision,
            approval=approval,
            request_hash=request_hash,
            action_fingerprint=fingerprint,
        )

    def _classify_collision(self, request: EvaluationRequest, *, started_at: datetime) -> EvaluationResult:
        request_hash = self._request_hash(request)
        with self.database.transaction() as repositories:
            credential = repositories.credentials.get(request.credential_id)
            task = repositories.tasks.get(request.task_id) if credential is not None else None
            principal = repositories.principals.get(credential.principal_id) if credential is not None else None
            if task is not None and principal is not None:
                request_hash = self._request_hash(
                    request,
                    acting_principal_id=principal.principal_id,
                    subject_principal_id=task.subject_principal_id,
                    tenant_id=task.tenant_id,
                    environment=task.environment,
                )
                candidate = ScopedIdempotencyRecord(
                    acting_principal_id=principal.principal_id,
                    subject_principal_id=task.subject_principal_id,
                    tenant_id=task.tenant_id,
                    environment=task.environment,
                    task_id=task.task_id,
                    operation=request.operation,
                    endpoint=request.endpoint,
                    key=request.idempotency_key,
                    request_hash=request_hash,
                    result_type="action",
                    result_id="candidate",
                    created_at=started_at,
                )
                existing = repositories.idempotency.get_scoped(candidate)
                if existing is not None:
                    if existing.request_hash != request_hash:
                        raise IdempotencyConflictError("idempotency key reused with a different request")
                    return self._evaluate_transaction(
                        repositories,
                        request,
                        started_at=started_at,
                        started_monotonic=self.clock.monotonic(),
                    )
            return EvaluationResult(
                outcome=DecisionOutcome.DENY,
                disposition="ACTION_FINGERPRINT_COLLISION",
                request_hash=request_hash,
                action_fingerprint="sha256:collision",
            )

    def _reuse_or_stale(
        self,
        repositories: RepositoryBundle,
        record: ScopedIdempotencyRecord,
        *,
        canonical_action: CanonicalAction,
        fingerprint: str,
        policy_snapshot_hash: str,
        registration_snapshot_hash: str,
        request_hash: str,
        authorization_binding_hash: str,
        now: datetime,
        approval_authority: object | None,
        replay_started_at: datetime,
        replay_started_monotonic: float,
    ) -> EvaluationResult:
        action = repositories.actions.get(record.result_id)
        decision = repositories.decisions.get_for_action(record.result_id)
        approval = repositories.approvals.get_for_action(record.result_id)
        timestamp_error = self._validate_persisted_timestamp_evidence(action, decision)
        if timestamp_error is not None:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition=timestamp_error,
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )
        if action is not None and decision is not None and decision.action_id != action.action_id:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="PERSISTED_WORKFLOW_INVALID",
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )

        state_disposition = self._replay_state_disposition(
            action=action,
            decision=decision,
            approval=approval,
            approval_authority=approval_authority,
        )
        if state_disposition is not None:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER if state_disposition == "PERSISTED_WORKFLOW_INVALID" else DecisionOutcome.DENY,
                disposition=state_disposition,
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )

        if action is None or decision is None:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="EXPIRY_VALIDATION_UNAVAILABLE",
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )
        persisted_start = action.evaluation_started_at_utc
        persisted_expiry = action.effective_expiry_utc
        decision_expiry = decision.effective_expiry_utc
        assert persisted_start is not None and persisted_expiry is not None and decision_expiry is not None
        if now < persisted_start:
            return EvaluationResult(
                outcome=DecisionOutcome.DEFER,
                disposition="CLOCK_INCONSISTENT",
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )
        reusable = (
            action is not None
            and decision is not None
            and action.canonical_action == canonical_action
            and action.action_fingerprint == fingerprint
            and decision.action_fingerprint == fingerprint
            and decision.policy_snapshot_hash == policy_snapshot_hash
            and decision.registration_snapshot_hash == registration_snapshot_hash
            and action.authorization_binding_hash == authorization_binding_hash
            and decision.authorization_binding_hash == authorization_binding_hash
            and now < persisted_expiry
            and now < decision_expiry
            and (
                approval is None
                or (
                    self._is_utc_timestamp(approval.binding.expires_at)
                    and approval.binding.expires_at == persisted_expiry
                    and now < approval.binding.expires_at
                )
            )
            and (
                approval is None
                or approval.binding.action_id == action.action_id
                and approval.binding.action_fingerprint == fingerprint
                and approval.binding.subject_principal_id == action.canonical_action.subject_principal_id
                and approval.binding.policy_snapshot_hash == decision.policy_snapshot_hash
                and approval.authority_policy_version_id == approval.binding.authority_policy_version_id
            )
        )
        if not reusable:
            return EvaluationResult(
                outcome=DecisionOutcome.DENY,
                disposition="DECISION_STALE",
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )
        final_expiry_disposition = self._replay_expiry_disposition(
            replay_started_at=replay_started_at,
            replay_started_monotonic=replay_started_monotonic,
            effective_expiry=persisted_expiry,
        )
        if final_expiry_disposition is not None:
            outcome = (
                DecisionOutcome.DEFER
                if final_expiry_disposition == "CLOCK_INCONSISTENT"
                else DecisionOutcome.DENY
            )
            return EvaluationResult(
                outcome=outcome,
                disposition=final_expiry_disposition,
                action=action,
                decision=decision,
                approval=approval,
                request_hash=request_hash,
                action_fingerprint=fingerprint,
            )
        if decision is None:
            raise PersistenceError("reusable workflow is missing its decision")
        return EvaluationResult(
            outcome=decision.outcome,
            disposition=decision.disposition,
            action=action,
            decision=decision,
            approval=approval,
            request_hash=request_hash,
            action_fingerprint=fingerprint,
            reused_existing_workflow=True,
        )

    @staticmethod
    def _replay_state_disposition(
        *,
        action: ActionProposal | None,
        decision: DecisionRecord | None,
        approval: ApprovalRecord | None,
        approval_authority: object | None,
    ) -> str | None:
        if action is None or decision is None:
            return "PERSISTED_WORKFLOW_INVALID"

        terminal_action_states = {
            ActionState.EXECUTION_PENDING,
            ActionState.EXECUTING,
            ActionState.SUCCEEDED,
            ActionState.FAILED,
            ActionState.OUTCOME_UNKNOWN,
            ActionState.DENIED,
            ActionState.CANCELLED,
            ActionState.EXPIRED,
            ActionState.INVALIDATED,
        }
        if action.state in terminal_action_states:
            return "DECISION_STALE"
        if decision.applicability in {
            DecisionApplicability.CONSUMED,
            DecisionApplicability.EXPIRED,
            DecisionApplicability.INVALIDATED,
            DecisionApplicability.SUPERSEDED,
        }:
            return "DECISION_STALE"
        if approval is not None and approval.state in {
            ApprovalState.DENIED,
            ApprovalState.CANCELLED,
            ApprovalState.EXPIRED,
            ApprovalState.INVALIDATED,
        }:
            return "DECISION_STALE"

        if decision.applicability != DecisionApplicability.APPLICABLE:
            return "DECISION_STALE"
        if decision.outcome == DecisionOutcome.ALLOW:
            if action.state != ActionState.AUTHORIZED or approval is not None:
                return "PERSISTED_WORKFLOW_INVALID"
            return None
        if decision.outcome == DecisionOutcome.REQUIRE_APPROVAL:
            if approval is None:
                return "PERSISTED_WORKFLOW_INVALID"
            if approval_authority is None:
                return "DECISION_STALE"
            is_valid_authority = getattr(approval_authority, "is_valid_configuration", None)
            if not callable(is_valid_authority) or not is_valid_authority():
                return "PERSISTED_WORKFLOW_INVALID"
            if getattr(approval_authority, "authority_policy_version_id", None) != approval.authority_policy_version_id:
                return "DECISION_STALE"
            if approval.authority_policy_version_id != approval.binding.authority_policy_version_id:
                return "PERSISTED_WORKFLOW_INVALID"
            if approval.state == ApprovalState.PENDING and action.state != ActionState.PENDING_APPROVAL:
                return "PERSISTED_WORKFLOW_INVALID"
            if approval.state == ApprovalState.APPROVED and action.state != ActionState.AUTHORIZED:
                return "PERSISTED_WORKFLOW_INVALID"
            if approval.state not in {ApprovalState.PENDING, ApprovalState.APPROVED}:
                return "PERSISTED_WORKFLOW_INVALID"
            return None
        return "DECISION_STALE"

    @staticmethod
    def _is_utc_timestamp(value: datetime) -> bool:
        return value.tzinfo is not None and value.utcoffset() == timedelta(0)

    def _replay_expiry_disposition(
        self,
        *,
        replay_started_at: datetime,
        replay_started_monotonic: float,
        effective_expiry: datetime,
    ) -> str | None:
        current_utc = self._utc(self.clock.now_utc())
        if current_utc < replay_started_at:
            return "CLOCK_INCONSISTENT"
        deadline = replay_started_monotonic + max(
            0.0, (effective_expiry - replay_started_at).total_seconds()
        )
        if current_utc >= effective_expiry or self.clock.monotonic() >= deadline:
            return "DECISION_STALE"
        return None

    @staticmethod
    def _policy_result(
        repositories: RepositoryBundle,
        policy_version: PolicyVersion,
        principal: Principal,
        agent: AgentRegistrationVersion,
        tool: ToolOperationRegistrationVersion,
        action: CanonicalAction,
    ) -> PolicyEvaluationResult:
        from aegisai.control.policy_engine import evaluate_policy

        context = PolicyEvaluationContext(
            tenant_id=action.tenant_id,
            environment=action.environment,
            principal_type=principal.principal_type,
            agent_id=agent.agent_id,
            tool_id=tool.tool_id,
            operation=action.operation,
            resource_kind=action.resource.kind,
        )
        return evaluate_policy(policy_version.document, context)

    @staticmethod
    def _deferred_policy_result(reason: str):
        from aegisai.domain.policies import PolicyEvaluationResult

        return PolicyEvaluationResult(outcome=DecisionOutcome.DEFER, reason_code=reason)

    @staticmethod
    def _authority_policy(
        repositories: RepositoryBundle,
        tenant_id: str,
        environment: str,
        tool_id: str,
        operation: str,
        resource_kind: str,
        resource_id: str,
        now: datetime,
    ):
        matches = [
            policy
            for policy in repositories.policies.list_authority_policies(tenant_id, environment)
            if policy.applies_to(
                tenant_id=tenant_id,
                environment=environment,
                tool_id=tool_id,
                operation=operation,
                resource_kind=resource_kind,
                resource_id=resource_id,
            )
            and (policy.effective_from is None or now >= policy.effective_from)
            and (policy.effective_until is None or now < policy.effective_until)
        ]
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _registration_hash(
        agent: AgentRegistrationVersion, tool: ToolOperationRegistrationVersion
    ) -> str:
        binding = RegistrationBinding(
            agent_registration_version_id=agent.version_id,
            agent_registration_hash=agent.content_hash,
            tool_operation_registration_version_id=tool.version_id,
            tool_operation_registration_hash=tool.content_hash,
            adapter_capability_version=tool.adapter_capability_version,
        )
        return binding.snapshot_hash

    @staticmethod
    def _policy_hash(repositories: RepositoryBundle, tenant_id: str, environment: str) -> str:
        policy = repositories.policies.get_active_version(tenant_id, environment)
        return policy.content_hash if policy is not None else "unresolved-policy"

    @staticmethod
    def _authorization_binding_hash(**values: object) -> str:
        return content_hash({"binding_version": 1, **values})

    @staticmethod
    def _effective_expiry(
        started_at: datetime,
        profile_ttl_seconds: int,
        requested: datetime | None,
        task_expiry: datetime | None,
        credential_expiry: datetime | None,
    ) -> datetime:
        expiry = started_at + timedelta(seconds=min(profile_ttl_seconds, EvaluationService.max_decision_ttl_seconds))
        for candidate in (requested, task_expiry, credential_expiry):
            if candidate is not None and candidate < expiry:
                expiry = candidate
        return expiry

    @staticmethod
    def _validate_resource_preconditions(
        profile: OperationSecurityProfile, request: EvaluationRequest
    ) -> str | None:
        preconditions = request.resource_preconditions
        if profile.requires_resource_preconditions and not preconditions:
            return "RESOURCE_PRECONDITIONS_REQUIRED"
        kinds = [precondition.kind for precondition in preconditions]
        if len(kinds) != len(set(kinds)):
            return "RESOURCE_PRECONDITIONS_MALFORMED"
        if any(
            not precondition.expected_value
            or precondition.expected_value != precondition.expected_value.strip()
            for precondition in preconditions
        ):
            return "RESOURCE_PRECONDITIONS_MALFORMED"
        required = frozenset(profile.required_precondition_kinds)
        if required and frozenset(kinds) != required:
            return "RESOURCE_PRECONDITIONS_MISMATCH"
        return None

    @staticmethod
    def _validate_persisted_timestamp_evidence(
        action: ActionProposal | None, decision: DecisionRecord | None
    ) -> str | None:
        if action is None or decision is None:
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        timestamps = (
            action.evaluation_started_at_utc,
            action.effective_expiry_utc,
            decision.evaluation_started_at_utc,
            decision.effective_expiry_utc,
        )
        if any(value is None for value in timestamps):
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        started = action.evaluation_started_at_utc
        expiry = action.effective_expiry_utc
        decision_started = decision.evaluation_started_at_utc
        decision_expiry = decision.effective_expiry_utc
        assert started is not None and expiry is not None
        assert decision_started is not None and decision_expiry is not None
        if any(value.tzinfo is None or value.utcoffset() != timedelta(0) for value in (started, expiry, decision_started, decision_expiry)):
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        if started != decision_started:
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        if expiry != decision_expiry:
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        if expiry < started:
            return "EXPIRY_VALIDATION_UNAVAILABLE"
        return None

    def _final_expiry_synthesis(self, synthesis, *, started_at: datetime, effective_expiry: datetime, started_monotonic: float):
        current_utc = self._utc(self.clock.now_utc())
        if current_utc < started_at:
            return synthesis.__class__(DecisionOutcome.DEFER, "CLOCK_INCONSISTENT")
        deadline = started_monotonic + max(0.0, (effective_expiry - started_at).total_seconds())
        if current_utc >= effective_expiry or self.clock.monotonic() >= deadline:
            return synthesis.__class__(DecisionOutcome.DEFER, "EVALUATION_EXPIRED")
        return synthesis

    def _assert_commit_deadline(
        self,
        *,
        started_at: datetime,
        started_monotonic: float,
        effective_expiry: datetime | None,
        should_check: bool,
    ) -> None:
        if not should_check:
            return
        current_utc = self._utc(self.clock.now_utc())
        if current_utc < started_at:
            raise EvaluationClockInconsistentError("trusted UTC clock rolled back before commit")
        if effective_expiry is None:
            raise EvaluationCommitExpiredError("effective expiry was not established")
        deadline = started_monotonic + max(0.0, (effective_expiry - started_at).total_seconds())
        if self.clock.monotonic() >= deadline:
            raise EvaluationCommitExpiredError("evaluation expired before commit")
        if current_utc >= effective_expiry:
            raise EvaluationCommitExpiredError("evaluation expired before commit")

    @staticmethod
    def _audit_event(
        action: ActionProposal,
        decision: DecisionRecord,
        actor: str,
        subject: str,
        occurred_at: datetime,
    ) -> AuditEventRecord:
        payload = {
            "action_id": action.action_id,
            "decision_id": decision.decision_id,
            "action_fingerprint": action.action_fingerprint,
            "outcome": decision.outcome,
            "disposition": decision.disposition,
        }
        return AuditEventRecord(
            event_id=EvaluationService._new_id("event"),
            stream_id=action.action_id,
            event_type="EVALUATION_DECIDED",
            actor_principal_id=actor,
            subject_principal_id=subject,
            payload=payload,
            occurred_at=occurred_at,
            event_hash=content_hash(payload),
        )

    @staticmethod
    def _new_id(prefix: str) -> str:
        return f"{prefix}_{uuid4().hex}"

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            raise PersistenceError("trusted clock returned a naive datetime")
        return value.astimezone(timezone.utc)

    @staticmethod
    def _unpersisted(
        request: EvaluationRequest,
        request_hash: str,
        disposition: str,
        outcome: DecisionOutcome,
    ) -> EvaluationResult:
        return EvaluationResult(
            outcome=outcome,
            disposition=disposition,
            request_hash=request_hash,
            action_fingerprint="sha256:unavailable",
        )

    @staticmethod
    def _request_hash(
        request: EvaluationRequest,
        *,
        acting_principal_id: str | None = None,
        subject_principal_id: str | None = None,
        tenant_id: str | None = None,
        environment: str | None = None,
    ) -> str:
        payload = request.model_dump(
            mode="python",
            exclude={"idempotency_key", "request_id", "subject_principal_id"},
        )
        payload.update(
            {
                "acting_principal_id": acting_principal_id,
                "subject_principal_id": subject_principal_id,
                "tenant_id": tenant_id,
                "environment": environment,
            }
        )
        return evaluation_request_hash(payload)
