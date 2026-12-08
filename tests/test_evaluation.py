from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from aegisai.application.contracts import EvaluationRequest
from aegisai.application.evaluation import EvaluationService
from aegisai.control.intent import IntentEvaluation, IntentMatch
from aegisai.control.risk import RiskDisposition, RiskEvaluation
from aegisai.domain.entities import TaskRecord
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    CredentialType,
    CredentialStatus,
    DecisionApplicability,
    DecisionOutcome,
    PrincipalType,
    RegistrationStatus,
    SideEffectClass,
)
from aegisai.domain.fingerprints import content_hash
from aegisai.domain.policies import (
    ApprovalAuthorityPolicy,
    PolicyDocument,
    PolicyRule,
    PolicyScope,
    PolicyVersion,
    OperationScope,
    ResourceScope,
)
from aegisai.domain.registrations import AgentRegistrationVersion, ToolOperationRegistrationVersion
from aegisai.domain.value_objects import OperationSecurityProfile, ResourceIdentity, ResourcePrecondition
from aegisai.identity.models import Credential, DelegationGrant, DelegationScope, Principal
from aegisai.storage.errors import IdempotencyConflictError
from aegisai.storage.sqlite import SQLiteDatabase


NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)


class FixedClock:
    def __init__(self, now: datetime = NOW, monotonic_value: float = 100.0) -> None:
        self.now = now
        self.monotonic_value = monotonic_value

    def now_utc(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.monotonic_value


def profile(**updates: object) -> OperationSecurityProfile:
    values: dict[str, object] = {
        "profile_id": "profile-v1",
        "side_effect_class": SideEffectClass.IDEMPOTENT_WRITE,
        "supports_conditional_execution": True,
        "required_scopes": frozenset({"evaluate:records"}),
    }
    values.update(updates)
    return OperationSecurityProfile(**values)


def build_policy() -> PolicyVersion:
    document = PolicyDocument(
        policy_id="policy-1",
        version_id="policy-v1",
        tenant_id="tenant-1",
        environment="sandbox",
        rules=(
            PolicyRule(
                rule_id="allow-update",
                effect=DecisionOutcome.ALLOW,
                scope=PolicyScope(
                    tenant_id="tenant-1",
                    environment="sandbox",
                    tool_id="records",
                    operation="update",
                    resource_kind="record",
                ),
                reason_code="POLICY_ALLOW",
            ),
        ),
    )
    return PolicyVersion(
        policy_id=document.policy_id,
        version_id=document.version_id,
        tenant_id=document.tenant_id,
        environment=document.environment,
        content_hash=content_hash(document),
        document=document,
        created_at=NOW,
        created_by="admin-1",
    )


def seed_database(path: Path, *, requires_approval: bool = False) -> SQLiteDatabase:
    database = SQLiteDatabase(path)
    human = Principal(
        principal_id="human-1",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
    )
    credential = Credential(
        credential_id="credential-1",
        principal_id=human.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="salted-hash",
        scopes=frozenset({"evaluate:records"}),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    task = TaskRecord(
        task_id="task-1",
        subject_principal_id=human.principal_id,
        session_id="session-1",
        agent_registration_version_id="agent-v1",
        original_request="Update the record",
        objective="Update the record",
        tenant_id="tenant-1",
        environment="sandbox",
        created_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    agent = AgentRegistrationVersion(
        agent_id="agent-1",
        version_id="agent-v1",
        software_reference="test-agent@1",
        tool_operation_version_ids=frozenset({"tool-v1"}),
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    tool = ToolOperationRegistrationVersion(
        tool_id="records",
        operation="update",
        version_id="tool-v1",
        adapter_id="mock-records",
        adapter_capability_version="1",
        operation_security_profile=profile(requires_human_approval=requires_approval),
        side_effect_class=SideEffectClass.IDEMPOTENT_WRITE,
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    policy = build_policy()
    with database.transaction() as repositories:
        repositories.principals.insert(human)
        repositories.credentials.insert(credential)
        repositories.tasks.insert(task)
        repositories.registrations.insert_agent(agent)
        repositories.registrations.insert_tool(tool)
        repositories.policies.insert_version(policy)
        repositories.policies.activate(
            activation_id="activation-1",
            policy_version_id=policy.version_id,
            tenant_id=policy.tenant_id,
            environment=policy.environment,
            activated_at=NOW,
            activated_by="admin-1",
        )
        if requires_approval:
            authority = ApprovalAuthorityPolicy(
                authority_policy_id="authority-1",
                authority_policy_version_id="authority-v1",
                tenant_id="tenant-1",
                environment="sandbox",
                operation_scope=OperationScope(tool_id="records", operation="update"),
                resource_scope=ResourceScope(kind="record", canonical_id="record-1"),
                content_hash="authority-hash-1",
                created_at=NOW,
            )
            repositories.policies.insert_authority_policy(authority)
    return database


def request(key: str = "key-1", *, expires_at: datetime | None = None) -> EvaluationRequest:
    return EvaluationRequest(
        request_id=f"request-{key}",
        credential_id="credential-1",
        idempotency_key=key,
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="tool-v1",
        operation="update",
        resource=ResourceIdentity(kind="record", canonical_id="record-1"),
        arguments={"value": "safe"},
        resource_preconditions=(ResourcePrecondition(kind="VERSION", expected_value="3"),),
        declared_intent="Update the record",
        requested_expires_at=expires_at,
    )


@given(st.text(min_size=1, max_size=16), st.text(min_size=1, max_size=16))
def test_request_hash_excludes_transport_request_id_and_idempotency_key(
    first_key: str, second_key: str
) -> None:
    first = request(first_key)
    second = first.model_copy(update={"request_id": "different-request", "idempotency_key": second_key})
    assert EvaluationService._request_hash(first) == EvaluationService._request_hash(second)


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("credential_id", "credential-2"),
        ("task_id", "task-2"),
        ("agent_registration_version_id", "agent-v2"),
        ("tool_operation_registration_version_id", "tool-v2"),
        ("operation", "delete"),
        ("resource", ResourceIdentity(kind="record", canonical_id="record-2")),
        ("arguments", {"value": "changed"}),
        ("declared_intent", "different intent"),
        ("resource_preconditions", (ResourcePrecondition(kind="VERSION", expected_value="4"),)),
        ("requested_expires_at", NOW + timedelta(minutes=1)),
        ("delegation_grant_id", "grant-2"),
        ("endpoint", "/actions/other"),
        ("context_refs", ("context-2",)),
    ),
)
def test_each_security_relevant_request_field_changes_hash(field: str, value: object) -> None:
    base = request()
    changed = base.model_copy(update={field: value})
    assert EvaluationService._request_hash(base) != EvaluationService._request_hash(changed)


def test_authoritative_subject_and_tenant_binding_change_hash() -> None:
    base = request()
    first = EvaluationService._request_hash(
        base,
        acting_principal_id="acting-1",
        subject_principal_id="subject-1",
        tenant_id="tenant-1",
        environment="sandbox",
    )
    second = EvaluationService._request_hash(
        base,
        acting_principal_id="acting-2",
        subject_principal_id="subject-2",
        tenant_id="tenant-2",
        environment="production",
    )
    assert first != second


def test_evaluation_persists_authorized_workflow_without_execution(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "evaluation.sqlite")
    result = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.ALLOW
    assert result.action is not None
    assert result.decision is not None
    assert result.action.state.value == "AUTHORIZED"
    assert result.operation_occurred is False
    with database.transaction() as repositories:
        assert repositories.actions.get(result.action.action_id) is not None
        assert repositories.decisions.get(result.decision.decision_id) is not None
        assert repositories.audit.list_stream(result.action.action_id)
    database.close()


def test_same_key_reuses_only_after_authoritative_binding_checks(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "reuse.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    second = service.evaluate(request())
    assert first.action is not None and second.action is not None
    assert second.action.action_id == first.action.action_id
    assert second.reused_existing_workflow
    database.close()


def test_same_key_with_different_hash_is_idempotency_conflict(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "idempotency-conflict.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    service.evaluate(request())
    with pytest.raises(IdempotencyConflictError):
        service.evaluate(request().model_copy(update={"arguments": {"value": "different"}}))
    database.close()


def test_same_key_rejects_stale_task_binding(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "stale-task.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None
    with database.transaction() as repositories:
        repositories.connection.execute(
            "UPDATE tasks SET row_version = row_version + 1 WHERE task_id = ?",
            ("task-1",),
        )
    second = service.evaluate(request())
    assert second.disposition == "DECISION_STALE"
    assert not second.reused_existing_workflow
    database.close()


def test_different_key_same_action_fingerprint_does_not_reuse_workflow(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "different-key.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request("key-1"))
    second = service.evaluate(request("key-2"))
    assert first.action is not None
    assert second.action is None
    assert second.request_hash == first.request_hash
    assert second.disposition == "ACTION_FINGERPRINT_COLLISION"
    database.close()


def replace_active_policy(database: SQLiteDatabase, document: PolicyDocument, version_id: str) -> None:
    version = PolicyVersion(
        policy_id=document.policy_id,
        version_id=version_id,
        tenant_id=document.tenant_id,
        environment=document.environment,
        content_hash=content_hash(document),
        document=document,
        created_at=NOW,
        created_by="admin-2",
    )
    with database.transaction() as repositories:
        repositories.policies.insert_version(version)
        repositories.policies.activate(
            activation_id=f"activation-{version_id}",
            policy_version_id=version_id,
            tenant_id=document.tenant_id,
            environment=document.environment,
            activated_at=NOW,
            activated_by="admin-2",
        )


def test_policy_require_approval_requires_valid_authority(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "policy-approval.sqlite", requires_approval=True)
    document = build_policy().document.model_copy(
        update={
            "version_id": "policy-require-approval",
            "rules": (build_policy().document.rules[0].model_copy(update={"effect": DecisionOutcome.REQUIRE_APPROVAL}),),
        }
    )
    replace_active_policy(database, document, "policy-require-approval")
    result = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.REQUIRE_APPROVAL
    assert result.disposition == "APPROVAL_REQUIRED_BY_POLICY"
    assert result.approval is not None
    database.close()


def test_policy_require_approval_without_or_with_malformed_authority_defers(tmp_path: Path) -> None:
    for malformed in (False, True):
        database = seed_database(tmp_path / f"policy-no-authority-{malformed}.sqlite")
        document = build_policy().document.model_copy(
            update={
                "version_id": f"policy-require-{malformed}",
                "rules": (build_policy().document.rules[0].model_copy(update={"effect": DecisionOutcome.REQUIRE_APPROVAL}),),
            }
        )
        replace_active_policy(database, document, f"policy-require-{malformed}")
        if malformed:
            with database.transaction() as repositories:
                repositories.policies.insert_authority_policy(
                    ApprovalAuthorityPolicy(
                        authority_policy_id="bad-authority",
                        authority_policy_version_id="bad-authority-v1",
                        tenant_id="tenant-1",
                        environment="sandbox",
                        operation_scope=OperationScope(tool_id="records", operation="update"),
                        resource_scope=ResourceScope(kind="record", canonical_id="record-1"),
                        eligible_credential_types=frozenset({"AGENT_SERVICE"}),
                        content_hash="bad-authority-hash",
                        created_at=NOW,
                    )
                )
        result = EvaluationService(database, clock=FixedClock()).evaluate(request())
        assert result.outcome == DecisionOutcome.DEFER
        assert result.disposition == "APPROVAL_AUTHORITY_UNAVAILABLE"
        database.close()


@pytest.mark.parametrize(
    "approval_state",
    (
        ApprovalState.DENIED,
        ApprovalState.CANCELLED,
        ApprovalState.EXPIRED,
        ApprovalState.INVALIDATED,
    ),
)
def test_terminal_approval_states_are_stale_on_same_key_replay(
    tmp_path: Path, approval_state: ApprovalState
) -> None:
    database = seed_database(tmp_path / f"terminal-approval-{approval_state.value}.sqlite", requires_approval=True)
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.approval is not None
    with database.transaction() as repositories:
        repositories.approvals.compare_and_set_state(
            first.approval.approval_id,
            expected=ApprovalState.PENDING,
            new=approval_state,
            expected_version=first.approval.row_version,
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    assert not replay.reused_existing_workflow
    assert replay.approval is not None and replay.approval.state == approval_state
    database.close()


def test_approved_pending_action_is_persisted_state_inconsistency(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "approved-pending-action.sqlite", requires_approval=True)
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None and first.approval is not None
    with database.transaction() as repositories:
        repositories.approvals.compare_and_set_state(
            first.approval.approval_id,
            expected=ApprovalState.PENDING,
            new=ApprovalState.APPROVED,
            expected_version=first.approval.row_version,
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.DEFER
    assert replay.disposition == "PERSISTED_WORKFLOW_INVALID"
    assert not replay.reused_existing_workflow
    database.close()


def test_approved_authorized_workflow_replays_without_becoming_allow(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "approved-authorized.sqlite", requires_approval=True)
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None and first.approval is not None
    with database.transaction() as repositories:
        repositories.approvals.compare_and_set_state(
            first.approval.approval_id,
            expected=ApprovalState.PENDING,
            new=ApprovalState.APPROVED,
            expected_version=first.approval.row_version,
        )
        repositories.actions.compare_and_set_state(
            first.action.action_id,
            expected_state=ActionState.PENDING_APPROVAL,
            expected_version=first.action.row_version,
            new_state=ActionState.AUTHORIZED,
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.REQUIRE_APPROVAL
    assert replay.disposition == "APPROVAL_REQUIRED"
    assert replay.reused_existing_workflow
    database.close()


def test_replay_rejects_persisted_decision_bound_to_another_action(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "decision-action-mismatch.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None and first.decision is not None
    contradictory = first.decision.model_copy(update={"action_id": "different-action-id"})
    with database.transaction() as repositories:
        repositories.connection.execute(
            "UPDATE decisions SET payload_json = ? WHERE decision_id = ?",
            (contradictory.model_dump_json(), contradictory.decision_id),
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.DEFER
    assert replay.disposition == "PERSISTED_WORKFLOW_INVALID"
    assert not replay.reused_existing_workflow
    database.close()


@pytest.mark.parametrize("advance_monotonic", (False, True))
def test_replay_expiry_is_checked_again_at_return_boundary(
    tmp_path: Path, advance_monotonic: bool
) -> None:
    database = seed_database(tmp_path / f"replay-expiry-{advance_monotonic}.sqlite")
    first = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert first.action is not None and first.action.effective_expiry_utc is not None

    class AdvancingReplayClock:
        def __init__(self) -> None:
            self.utc_calls = 0
            self.monotonic_calls = 0

        def now_utc(self) -> datetime:
            self.utc_calls += 1
            return (
                NOW + timedelta(minutes=6)
                if self.utc_calls > 1 and not advance_monotonic
                else NOW
            )

        def monotonic(self) -> float:
            self.monotonic_calls += 1
            return 401.0 if self.monotonic_calls > 1 and advance_monotonic else 100.0

    replay = EvaluationService(database, clock=AdvancingReplayClock()).evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    assert not replay.reused_existing_workflow
    database.close()


def test_exact_approval_expiry_makes_pending_replay_stale(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "approval-exact-expiry.sqlite", requires_approval=True)
    first = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert first.approval is not None
    replay = EvaluationService(
        database,
        clock=FixedClock(now=first.approval.binding.expires_at),
    ).evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    assert not replay.reused_existing_workflow
    database.close()


@pytest.mark.parametrize(
    "decision_state",
    (
        DecisionApplicability.CONSUMED,
        DecisionApplicability.EXPIRED,
        DecisionApplicability.INVALIDATED,
        DecisionApplicability.SUPERSEDED,
    ),
)
def test_inapplicable_decision_states_are_stale_on_same_key_replay(
    tmp_path: Path, decision_state: DecisionApplicability
) -> None:
    database = seed_database(tmp_path / f"terminal-decision-{decision_state.value}.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.decision is not None
    with database.transaction() as repositories:
        repositories.decisions.compare_and_set_applicability(
            first.decision.decision_id,
            expected=DecisionApplicability.APPLICABLE,
            new=decision_state,
            expected_version=first.decision.row_version,
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    assert not replay.reused_existing_workflow
    database.close()


@pytest.mark.parametrize(
    "action_state",
    (ActionState.CANCELLED, ActionState.EXPIRED, ActionState.INVALIDATED, ActionState.EXECUTION_PENDING),
)
def test_terminal_action_states_are_stale_on_same_key_replay(
    tmp_path: Path, action_state: ActionState
) -> None:
    requires_approval = action_state in {
        ActionState.CANCELLED,
        ActionState.EXPIRED,
        ActionState.INVALIDATED,
    }
    database = seed_database(
        tmp_path / f"terminal-action-{action_state.value}.sqlite",
        requires_approval=requires_approval,
    )
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None
    with database.transaction() as repositories:
        repositories.actions.compare_and_set_state(
            first.action.action_id,
            expected_state=(
                ActionState.PENDING_APPROVAL if requires_approval else ActionState.AUTHORIZED
            ),
            expected_version=first.action.row_version,
            new_state=action_state,
        )
    replay = service.evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    assert not replay.reused_existing_workflow
    database.close()


def test_hard_deny_wins_over_policy_require_approval(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "policy-deny-approval.sqlite", requires_approval=True)
    base = build_policy().document
    document = base.model_copy(
        update={
            "version_id": "policy-deny-approval",
            "rules": (
                base.rules[0].model_copy(update={"effect": DecisionOutcome.REQUIRE_APPROVAL}),
                base.rules[0].model_copy(
                    update={"rule_id": "hard-deny", "effect": DecisionOutcome.DENY, "hard_deny": True}
                ),
            ),
        }
    )
    replace_active_policy(database, document, "policy-deny-approval")
    result = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.DENY
    assert result.approval is None
    database.close()


def test_missing_malformed_and_mismatched_preconditions_never_allow(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "preconditions.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    missing = service.evaluate(request().model_copy(update={"resource_preconditions": ()}))
    malformed = service.evaluate(
        request("malformed").model_copy(
            update={"resource_preconditions": (ResourcePrecondition(kind="VERSION", expected_value=" 3"),)}
        )
    )
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("tool-v1")
        assert tool is not None
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (
                tool.model_copy(
                    update={
                        "operation_security_profile": profile(
                            required_precondition_kinds=frozenset({"ETAG"})
                        )
                    }
                ).model_dump_json(),
                "tool-v1",
            ),
        )
    mismatched = EvaluationService(database, clock=FixedClock()).evaluate(request("mismatched"))
    assert missing.disposition == "RESOURCE_PRECONDITIONS_REQUIRED"
    assert malformed.disposition == "RESOURCE_PRECONDITIONS_MALFORMED"
    assert mismatched.disposition == "RESOURCE_PRECONDITIONS_MISMATCH"
    assert all(result.outcome != DecisionOutcome.ALLOW for result in (missing, malformed, mismatched))
    database.close()


def test_task_bound_agent_registration_mismatch_denies(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "task-agent-binding.sqlite")
    with database.transaction() as repositories:
        repositories.registrations.insert_agent(
            AgentRegistrationVersion(
                agent_id="agent-2",
                version_id="agent-v2",
                software_reference="test-agent@2",
                tool_operation_version_ids=frozenset({"tool-v1"}),
                status=RegistrationStatus.ACTIVE,
                effective_from=NOW - timedelta(minutes=1),
            )
        )
    result = EvaluationService(database, clock=FixedClock()).evaluate(
        request("agent-mismatch").model_copy(update={"agent_registration_version_id": "agent-v2"})
    )
    assert result.outcome == DecisionOutcome.DENY
    assert result.disposition == "TASK_AGENT_REGISTRATION_MISMATCH"
    database.close()


def test_expired_revoked_and_missing_scope_credentials_do_not_authorize(tmp_path: Path) -> None:
    cases = (
        {"expires_at": NOW - timedelta(seconds=1)},
        {"status": CredentialStatus.REVOKED},
        {"scopes": frozenset()},
    )
    for index, update in enumerate(cases):
        database = seed_database(tmp_path / f"credential-case-{index}.sqlite")
        with database.transaction() as repositories:
            credential = repositories.credentials.get("credential-1")
            assert credential is not None
            repositories.connection.execute(
                "UPDATE credentials SET payload_json = ?, status = ? WHERE credential_id = ?",
                (
                    credential.model_copy(update=update).model_dump_json(),
                    credential.model_copy(update=update).status,
                    credential.credential_id,
                ),
            )
        result = EvaluationService(database, clock=FixedClock()).evaluate(request())
        assert result.outcome == DecisionOutcome.DENY
        if index < 2:
            assert result.action is None
        database.close()


def test_cross_tenant_and_environment_requests_are_denied(tmp_path: Path) -> None:
    for index, update in enumerate(({"tenant_id": "tenant-2"}, {"environment": "production"})):
        database = seed_database(tmp_path / f"boundary-{index}.sqlite")
        with database.transaction() as repositories:
            principal = repositories.principals.get("human-1")
            assert principal is not None
            changed = principal.model_copy(update=update)
            repositories.connection.execute(
                "UPDATE principals SET payload_json = ? WHERE principal_id = ?",
                (changed.model_dump_json(), changed.principal_id),
            )
        result = EvaluationService(database, clock=FixedClock()).evaluate(request())
        assert result.outcome == DecisionOutcome.DENY
        assert result.disposition in {"TENANT_OR_ENVIRONMENT_MISMATCH", "UNKNOWN_SUBJECT"}
        database.close()


def test_ambiguous_intent_and_risk_combinations_fail_closed_or_require_approval(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "ambiguous-intent.sqlite")
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("tool-v1")
        assert tool is not None
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (tool.model_copy(update={"operation_security_profile": profile(requires_intent_verification=True)}).model_dump_json(), "tool-v1"),
        )
    ambiguous = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert ambiguous.outcome == DecisionOutcome.DEFER
    assert ambiguous.disposition == "INTENT_UNCERTAIN"
    database.close()

    database = seed_database(tmp_path / "risk-combinations.sqlite", requires_approval=True)
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("tool-v1")
        assert tool is not None
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (
                tool.model_copy(
                    update={
                        "operation_security_profile": profile(
                            requires_risk_evaluation=True,
                            risk_requires_approval=True,
                        )
                    }
                ).model_dump_json(),
                "tool-v1",
            ),
        )
    unavailable = EvaluationService(database, clock=FixedClock()).evaluate(request("risk-unavailable"))
    assert unavailable.outcome == DecisionOutcome.DEFER
    assert unavailable.disposition == "RISK_UNAVAILABLE"
    database.close()
    database = seed_database(tmp_path / "risk-accepted.sqlite", requires_approval=True)
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("tool-v1")
        assert tool is not None
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (
                tool.model_copy(
                    update={
                        "operation_security_profile": profile(
                            requires_risk_evaluation=True,
                            risk_requires_approval=True,
                        )
                    }
                ).model_dump_json(),
                "tool-v1",
            ),
        )
    accepted = EvaluationService(
        database,
        clock=FixedClock(),
        risk_evaluator=lambda _task, _action: RiskEvaluation(
            disposition=RiskDisposition.ACCEPT,
            evaluator_version="risk-v1",
        ),
    ).evaluate(request("risk-approval"))
    assert accepted.outcome == DecisionOutcome.REQUIRE_APPROVAL
    assert accepted.approval is not None
    database.close()


def test_human_approval_is_pending_and_not_executable(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "approval.sqlite", requires_approval=True)
    result = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.REQUIRE_APPROVAL
    assert result.approval is not None
    assert result.approval.state.value == "PENDING"
    assert result.action is not None
    assert result.action.state.value == "PENDING_APPROVAL"
    database.close()


def test_intent_mismatch_denies_before_approval(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "intent.sqlite")
    tool = None
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("tool-v1")
        assert tool is not None
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (tool.model_copy(update={"operation_security_profile": profile(requires_intent_verification=True)}).model_dump_json(), "tool-v1"),
        )
    service = EvaluationService(
        database,
        clock=FixedClock(),
        intent_verifier=lambda _task, _action: IntentEvaluation(
            match=IntentMatch.MISMATCH,
            verifier_version="test-verifier-v1",
        ),
    )
    result = service.evaluate(request())
    assert result.outcome == DecisionOutcome.DENY
    assert result.disposition == "INTENT_MISMATCH"
    database.close()


def test_requested_expiry_already_passed_is_denied(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "expired-request.sqlite")
    result = EvaluationService(database, clock=FixedClock()).evaluate(
        request(expires_at=NOW - timedelta(seconds=1))
    )
    assert result.outcome == DecisionOutcome.DENY
    assert result.disposition == "REQUESTED_EXPIRY_ALREADY_EXPIRED"
    assert result.approval is None
    database.close()


class AdvancingClock(FixedClock):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def now_utc(self) -> datetime:
        self.calls += 1
        return NOW if self.calls == 1 else NOW + timedelta(minutes=6)

    def monotonic(self) -> float:
        return 100.0 if self.calls <= 1 else 500.0


def test_evaluation_expiring_during_processing_defers(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "processing-expiry.sqlite")
    result = EvaluationService(database, clock=AdvancingClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.DEFER
    assert result.disposition == "EVALUATION_EXPIRED"
    assert result.approval is None
    database.close()


def test_expiry_at_exact_deadline_returns_stale_replay(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "exact-expiry.sqlite")
    first = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert first.action is not None
    replay = EvaluationService(
        database,
        clock=FixedClock(now=first.action.effective_expiry_utc),
    ).evaluate(request())
    assert replay.outcome == DecisionOutcome.DENY
    assert replay.disposition == "DECISION_STALE"
    database.close()


def test_clock_rollback_during_evaluation_defers(tmp_path: Path) -> None:
    class RollbackClock(FixedClock):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        def now_utc(self) -> datetime:
            self.calls += 1
            return NOW if self.calls == 1 else NOW - timedelta(seconds=1)

    database = seed_database(tmp_path / "evaluation-rollback.sqlite")
    result = EvaluationService(database, clock=RollbackClock()).evaluate(request())
    assert result.outcome == DecisionOutcome.DEFER
    assert result.disposition == "CLOCK_INCONSISTENT"
    database.close()


def test_restart_clock_rollback_fails_closed_without_refreshing_expiry(tmp_path: Path) -> None:
    path = tmp_path / "rollback-restart.sqlite"
    database = seed_database(path)
    first = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert first.action is not None
    persisted_expiry = first.action.expires_at
    database.close()

    restarted = SQLiteDatabase(path)
    result = EvaluationService(
        restarted,
        clock=FixedClock(now=NOW - timedelta(seconds=1), monotonic_value=1.0),
    ).evaluate(request())
    assert result.outcome == DecisionOutcome.DEFER
    assert result.disposition == "CLOCK_INCONSISTENT"
    assert result.action is not None
    assert result.action.expires_at == persisted_expiry
    restarted.close()


def test_precommit_expiry_rolls_back_every_workflow_record(tmp_path: Path) -> None:
    path = tmp_path / "precommit-expiry.sqlite"
    clock = FixedClock()
    database = seed_database(path)
    database.before_commit = lambda: setattr(clock, "now", NOW + timedelta(minutes=6))
    result = EvaluationService(database, clock=clock).evaluate(request())
    assert result.outcome == DecisionOutcome.DEFER
    assert result.disposition == "EVALUATION_EXPIRED"
    counts = {
        table: database._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("actions", "decisions", "approvals", "idempotency_records", "audit_events")
    }
    assert counts == {"actions": 0, "decisions": 0, "approvals": 0, "idempotency_records": 0, "audit_events": 0}
    database.close()


def test_missing_naive_non_utc_and_contradictory_persisted_timestamps_fail_closed(tmp_path: Path) -> None:
    invalid_updates = (
        {"evaluation_started_at_utc": None},
        {"evaluation_started_at_utc": datetime(2026, 10, 25, 12, 0)},
        {"evaluation_started_at_utc": NOW + timedelta(hours=1)},
        {"effective_expiry_utc": NOW - timedelta(seconds=1)},
    )
    for index, update in enumerate(invalid_updates):
        database = seed_database(tmp_path / f"invalid-timestamp-{index}.sqlite")
        first = EvaluationService(database, clock=FixedClock()).evaluate(request())
        assert first.action is not None and first.decision is not None
        action = first.action.model_copy(update=update)
        decision = first.decision.model_copy(update=update)
        with database.transaction() as repositories:
            repositories.connection.execute(
                "UPDATE actions SET payload_json = ? WHERE action_id = ?",
                (action.model_dump_json(), action.action_id),
            )
            repositories.connection.execute(
                "UPDATE decisions SET payload_json = ? WHERE decision_id = ?",
                (decision.model_dump_json(), decision.decision_id),
            )
        replay = EvaluationService(database, clock=FixedClock()).evaluate(request())
        assert replay.outcome == DecisionOutcome.DEFER
        assert replay.disposition == "EXPIRY_VALIDATION_UNAVAILABLE"
        database.close()


def test_valid_replay_after_restart_keeps_original_expiry(tmp_path: Path) -> None:
    path = tmp_path / "valid-restart.sqlite"
    database = seed_database(path)
    first = EvaluationService(database, clock=FixedClock()).evaluate(request())
    assert first.action is not None
    original_expiry = first.action.effective_expiry_utc
    database.close()
    restarted = SQLiteDatabase(path)
    replay = EvaluationService(restarted, clock=FixedClock(now=NOW + timedelta(minutes=1))).evaluate(request())
    assert replay.reused_existing_workflow
    assert replay.action is not None
    assert replay.action.effective_expiry_utc == original_expiry
    restarted.close()


def test_authorization_binding_mutations_invalidate_same_key_replay(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "binding-mutations.sqlite")
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.action is not None
    with database.transaction() as repositories:
        credential = repositories.credentials.get("credential-1")
        tool = repositories.registrations.get_tool("tool-v1")
        assert credential is not None and tool is not None
        repositories.connection.execute(
            "UPDATE credentials SET row_version = row_version + 1 WHERE credential_id = ?",
            (credential.credential_id,),
        )
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET row_version = row_version + 1 WHERE version_id = ?",
            (tool.version_id,),
        )
    stale = service.evaluate(request())
    assert stale.disposition == "DECISION_STALE"
    assert not stale.reused_existing_workflow
    database.close()


def test_approval_authority_mutation_invalidates_same_key_replay(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "authority-mutation.sqlite", requires_approval=True)
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(request())
    assert first.approval is not None
    with database.transaction() as repositories:
        authority = repositories.policies.list_authority_policies("tenant-1", "sandbox")[0]
        repositories.policies.insert_authority_policy(
            authority.model_copy(
                update={
                    "authority_policy_version_id": "authority-v2",
                    "content_hash": "authority-hash-2",
                }
            )
        )
    stale = service.evaluate(request())
    assert stale.disposition == "DECISION_STALE"
    assert not stale.reused_existing_workflow
    database.close()


def test_delegation_mutation_invalidates_same_key_replay(tmp_path: Path) -> None:
    database = seed_database(tmp_path / "delegation-mutation.sqlite")
    with database.transaction() as repositories:
        repositories.principals.insert(
            Principal(
                principal_id="subject-1",
                principal_type=PrincipalType.HUMAN,
                tenant_id="tenant-1",
                environment="sandbox",
            )
        )
        repositories.principals.insert(
            Principal(
                principal_id="service-1",
                principal_type=PrincipalType.SERVICE,
                tenant_id="tenant-1",
                environment="sandbox",
            )
        )
        repositories.credentials.insert(
            Credential(
                credential_id="service-credential",
                principal_id="service-1",
                credential_type=CredentialType.AGENT_SERVICE,
                credential_hash="service-hash",
                scopes=frozenset({"evaluate:records"}),
                issued_at=NOW - timedelta(minutes=1),
                expires_at=NOW + timedelta(minutes=10),
            )
        )
        task = repositories.tasks.get("task-1")
        assert task is not None
        changed_task = task.model_copy(update={"subject_principal_id": "subject-1"})
        repositories.connection.execute(
            "UPDATE tasks SET subject_principal_id = ?, payload_json = ? WHERE task_id = ?",
            ("subject-1", changed_task.model_dump_json(), "task-1"),
        )
        repositories.delegations.insert(
            DelegationGrant(
                grant_id="grant-1",
                subject_principal_id="subject-1",
                acting_principal_id="service-1",
                scope=DelegationScope(
                    tenant_id="tenant-1",
                    environment="sandbox",
                    task_id="task-1",
                    operation="update",
                    resource_kind="record",
                    resource_id="record-1",
                ),
                issued_at=NOW - timedelta(minutes=1),
                expires_at=NOW + timedelta(minutes=10),
            )
        )
    delegated_request = request("delegated-replay").model_copy(
        update={
            "credential_id": "service-credential",
            "subject_principal_id": "subject-1",
            "delegation_grant_id": "grant-1",
        }
    )
    service = EvaluationService(database, clock=FixedClock())
    first = service.evaluate(delegated_request)
    assert first.action is not None
    with database.transaction() as repositories:
        repositories.connection.execute(
            "UPDATE delegations SET row_version = row_version + 1 WHERE grant_id = ?",
            ("grant-1",),
        )
    stale = service.evaluate(delegated_request)
    assert stale.disposition == "DECISION_STALE"
    assert not stale.reused_existing_workflow
    database.close()


def test_concurrent_same_fingerprint_different_keys_has_one_atomic_winner(tmp_path: Path) -> None:
    path = tmp_path / "collision-race.sqlite"
    seed = seed_database(path, requires_approval=True)
    seed.close()
    from threading import Barrier

    barrier = Barrier(2)

    def worker(key: str) -> tuple[str, str | None, str]:
        database = SQLiteDatabase(path)
        try:
            barrier.wait()
            result = EvaluationService(database, clock=FixedClock()).evaluate(request(key))
            return result.disposition, result.action.action_id if result.action else None, result.request_hash
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(worker, ("race-1", "race-2")))
    assert {disposition for disposition, _, _ in results} == {
        "APPROVAL_REQUIRED",
        "ACTION_FINGERPRINT_COLLISION",
    }
    winner_ids = {action_id for disposition, action_id, _ in results if disposition == "APPROVAL_REQUIRED"}
    collision_results = [result for result in results if result[0] == "ACTION_FINGERPRINT_COLLISION"]
    assert len(winner_ids) == 1
    assert collision_results[0][1] is None
    assert collision_results[0][2] == results[0][2]

    check = SQLiteDatabase(path)
    counts = {
        table: check._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("actions", "decisions", "approvals", "idempotency_records", "audit_events")
    }
    assert counts == {
        "actions": 1,
        "decisions": 1,
        "approvals": 1,
        "idempotency_records": 1,
        "audit_events": 1,
    }
    check.close()


def test_concurrent_identical_evaluations_reuse_one_workflow(tmp_path: Path) -> None:
    path = tmp_path / "evaluation-same-key-race.sqlite"
    seed_database(path).close()
    from threading import Barrier

    barrier = Barrier(2)

    def worker() -> tuple[str, str | None, bool]:
        database = SQLiteDatabase(path)
        try:
            barrier.wait()
            result = EvaluationService(database, clock=FixedClock()).evaluate(request())
            return result.disposition, result.action.action_id if result.action else None, result.reused_existing_workflow
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: worker(), range(2)))
    assert all(action_id is not None for _, action_id, _ in results)
    assert len({action_id for _, action_id, _ in results}) == 1
    assert sorted(reused for _, _, reused in results) == [False, True]
    assert {disposition for disposition, _, _ in results} <= {
        "ALLOWED_ALL_MANDATORY_CHECKS_PASSED"
    }
    check = SQLiteDatabase(path)
    counts = {
        table: check._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("actions", "decisions", "approvals", "idempotency_records", "audit_events")
    }
    assert counts == {
        "actions": 1,
        "decisions": 1,
        "approvals": 0,
        "idempotency_records": 1,
        "audit_events": 1,
    }
    check.close()


def test_migration_three_adds_revisions_and_authority_table(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "migration-three.sqlite")
    assert database._connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 4
    task_columns = {
        row["name"] for row in database._connection.execute("PRAGMA table_info(tasks)").fetchall()
    }
    assert {"state", "row_version"} <= task_columns
    authority = database._connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'approval_authority_policy_versions'"
    ).fetchone()
    assert authority is not None
    database.close()
