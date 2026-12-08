from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aegisai.application.contracts import EvaluationRequest
from aegisai.application.evaluation import EvaluationService
from aegisai.domain.enums import (
    CredentialType,
    DecisionOutcome,
    ExecutionState,
    ApprovalState,
    CredentialStatus,
    PrincipalType,
    RegistrationStatus,
    SideEffectClass,
)
from aegisai.domain.fingerprints import content_hash
from aegisai.domain.policies import (
    ApprovalAuthorityPolicy,
    OperationScope,
    PolicyDocument,
    PolicyRule,
    PolicyScope,
    PolicyVersion,
)
from aegisai.domain.registrations import AgentRegistrationVersion, ToolOperationRegistrationVersion
from aegisai.domain.value_objects import OperationSecurityProfile, ResourceIdentity, ResourcePrecondition
from aegisai.enforcement.document_store import MockDocumentStore, ResourceStoreError, ResourceStoreUnavailable
from aegisai.enforcement.gateway import ExecutionGateway, ExecutionRequest, ExecutionResult
from aegisai.identity.models import Credential, Principal
from aegisai.storage.sqlite import SQLiteDatabase


NOW = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)


class MutableClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def now_utc(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.now.timestamp()


def identity() -> ResourceIdentity:
    return ResourceIdentity(
        kind="mock_document",
        canonical_id='{"collection":"reports","document":"doc-1","environment":"sandbox","tenant":"tenant-1"}',
    )


def request(key: str = "execution-key") -> EvaluationRequest:
    return EvaluationRequest(
        request_id=f"request-{key}",
        credential_id="credential-1",
        idempotency_key=f"evaluation-{key}",
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="document-tool-v1",
        operation="update_document",
        resource=identity(),
        arguments={"content": {"state": "UPDATED"}},
        resource_preconditions=(ResourcePrecondition(kind="VERSION", expected_value="1"),),
    )


def seed(path: Path, *, requires_approval: bool = False) -> SQLiteDatabase:
    database = SQLiteDatabase(path)
    principal = Principal(
        principal_id="principal-1",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
        scopes=frozenset({"document:update"}),
    )
    credential = Credential(
        credential_id="credential-1",
        principal_id=principal.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="test-hash",
        scopes=frozenset({"document:update"}),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    from aegisai.domain.entities import TaskRecord

    task = TaskRecord(
        task_id="task-1",
        subject_principal_id=principal.principal_id,
        session_id="session-1",
        agent_registration_version_id="agent-v1",
        original_request="Update the document",
        objective="Update the document",
        tenant_id="tenant-1",
        environment="sandbox",
        created_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    agent = AgentRegistrationVersion(
        agent_id="agent-1",
        version_id="agent-v1",
        software_reference="agent@1",
        tool_operation_version_ids=frozenset({"document-tool-v1"}),
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    profile = OperationSecurityProfile(
        profile_id="document-update-profile",
        requires_human_approval=requires_approval,
        side_effect_class=SideEffectClass.CONDITIONALLY_IDEMPOTENT_WRITE,
        supports_conditional_execution=True,
        required_scopes=frozenset({"document:update"}),
    )
    tool = ToolOperationRegistrationVersion(
        tool_id="document-store",
        operation="update_document",
        version_id="document-tool-v1",
        adapter_id="mock-document-store",
        adapter_capability_version="v1",
        operation_security_profile=profile,
        side_effect_class=SideEffectClass.CONDITIONALLY_IDEMPOTENT_WRITE,
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    policy_document = PolicyDocument(
        policy_id="policy-1",
        version_id="policy-v1",
        tenant_id="tenant-1",
        environment="sandbox",
        rules=(
            PolicyRule(
                rule_id="allow-document-update",
                effect=DecisionOutcome.ALLOW,
                scope=PolicyScope(
                    tenant_id="tenant-1",
                    environment="sandbox",
                    tool_id="document-store",
                    operation="update_document",
                    resource_kind="mock_document",
                ),
                reason_code="POLICY_ALLOW",
            ),
        ),
    )
    policy = PolicyVersion(
        policy_id=policy_document.policy_id,
        version_id=policy_document.version_id,
        tenant_id=policy_document.tenant_id,
        environment=policy_document.environment,
        content_hash=content_hash(policy_document),
        document=policy_document,
        created_at=NOW,
        created_by="admin-1",
    )
    with database.transaction() as repositories:
        repositories.principals.insert(principal)
        repositories.credentials.insert(credential)
        repositories.tasks.insert(task)
        repositories.registrations.insert_agent(agent)
        repositories.registrations.insert_tool(tool)
        repositories.policies.insert_version(policy)
        repositories.policies.activate(
            activation_id="activation-1",
            policy_version_id=policy.version_id,
            tenant_id="tenant-1",
            environment="sandbox",
            activated_at=NOW,
            activated_by="admin-1",
        )
        if requires_approval:
            repositories.policies.insert_authority_policy(
                ApprovalAuthorityPolicy(
                    authority_policy_id="authority-1",
                    authority_policy_version_id="authority-v1",
                    tenant_id="tenant-1",
                    environment="sandbox",
                    operation_scope=OperationScope(tool_id="document-store", operation="update_document"),
                    content_hash="authority-hash-1",
                    created_at=NOW,
                )
            )
    return database


def evaluated_action(database: SQLiteDatabase, key: str = "execution-key"):
    result = EvaluationService(database, clock=MutableClock()).evaluate(request(key))
    assert result.action is not None and result.decision is not None
    return result


def test_gateway_updates_versioned_document_once_and_reuses_same_key(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway.sqlite")
    resource = MockDocumentStore(tmp_path / "resource.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database)
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())

    first = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-key",
        ),
        credential_id="credential-1",
    )
    duplicate = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-key",
        ),
        credential_id="credential-1",
    )

    assert first.state.value == "SUCCEEDED"
    assert first.operation_occurred is True
    assert duplicate.reused_existing_attempt
    assert duplicate.execution_attempt_id == first.execution_attempt_id
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    with database.transaction() as repositories:
        assert repositories.audit.verify_chain().valid
    database.close()
    resource.close()


def test_gateway_rejects_stale_document_version_without_mutation(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-stale-resource.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-stale.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "stale-resource")
    setup_fence = resource.register_fence(
        identity(),
        execution_attempt_id="setup-attempt",
        worker_id="setup-worker",
        invocation_token="setup-invocation",
        fence_token="setup-fence",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    setup_result = resource.apply_update(
        identity(),
        content={"state": "OTHER"},
        expected_version=1,
        invocation_token="setup-invocation",
        fence_token=setup_fence.fence_token,
        fencing_epoch=setup_fence.fencing_epoch,
    )
    assert setup_result.status == "APPLIED"
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())

    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-stale-resource",
        ),
        credential_id="credential-1",
    )

    assert outcome.state.value == "FAILED"
    assert outcome.operation_occurred is False
    assert resource.read_document(identity()) == (2, {"state": "OTHER"})
    database.close()
    resource.close()


def test_gateway_rejects_required_approval_without_approved_record(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-approval.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-approval.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "approval-required")
    assert result.decision is not None
    required = result.decision.model_copy(update={"outcome": DecisionOutcome.REQUIRE_APPROVAL})
    with database.transaction() as repositories:
        repositories.connection.execute(
            "UPDATE decisions SET payload_json = ? WHERE decision_id = ?",
            (required.model_dump_json(), required.decision_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-approval-required",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "APPROVAL_REQUIRED"
    assert outcome.operation_occurred is False
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_requires_current_credential_scope_at_execution(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-scope-revocation.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-scope-revocation.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "scope-revocation")
    with database.transaction() as repositories:
        credential = repositories.credentials.get("credential-1")
        assert credential is not None
        revoked_scope = credential.model_copy(update={"scopes": frozenset()})
        repositories.connection.execute(
            "UPDATE credentials SET payload_json = ? WHERE credential_id = ?",
            (revoked_scope.model_dump_json(), credential.credential_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-scope-revocation",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "MISSING_REQUIRED_SCOPE"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


@pytest.mark.parametrize("mutation", ("revoked", "expired"))
def test_gateway_rejects_currently_invalid_execution_credential(
    tmp_path: Path, mutation: str
) -> None:
    database = seed(tmp_path / f"gateway-credential-{mutation}.sqlite")
    resource = MockDocumentStore(tmp_path / f"resource-credential-{mutation}.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, f"credential-{mutation}")
    with database.transaction() as repositories:
        credential = repositories.credentials.get("credential-1")
        assert credential is not None
        changed = credential.model_copy(
            update={
                "status": CredentialStatus.REVOKED
                if mutation == "revoked"
                else credential.status,
                "expires_at": NOW - timedelta(seconds=1) if mutation == "expired" else credential.expires_at,
            }
        )
        repositories.connection.execute(
            "UPDATE credentials SET payload_json = ? WHERE credential_id = ?",
            (changed.model_dump_json(), credential.credential_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key=f"execution-credential-{mutation}",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "CREDENTIAL_NOT_ACTIVE"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_rejects_expired_task_and_registration_at_execution(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-freshness.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-freshness.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "freshness")
    with database.transaction() as repositories:
        task = repositories.tasks.get("task-1")
        tool = repositories.registrations.get_tool("document-tool-v1")
        assert task is not None and tool is not None
        expired_task = task.model_copy(update={"expires_at": NOW - timedelta(seconds=1)})
        expired_tool = tool.model_copy(update={"effective_until": NOW - timedelta(seconds=1)})
        repositories.connection.execute(
            "UPDATE tasks SET payload_json = ? WHERE task_id = ?",
            (expired_task.model_dump_json(), task.task_id),
        )
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (expired_tool.model_dump_json(), tool.version_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-freshness",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "TASK_CONTEXT_INVALID"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_rejects_registration_outside_effective_window(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-registration-window.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-registration-window.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "registration-window")
    with database.transaction() as repositories:
        tool = repositories.registrations.get_tool("document-tool-v1")
        assert tool is not None
        expired_tool = tool.model_copy(update={"effective_until": NOW - timedelta(seconds=1)})
        repositories.connection.execute(
            "UPDATE tool_operation_registration_versions SET payload_json = ? WHERE version_id = ?",
            (expired_tool.model_dump_json(), tool.version_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-registration-window",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "REGISTRATION_REVOKED"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_revalidates_policy_after_claim_before_resource_invocation(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-pre-dispatch-policy.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-pre-dispatch-policy.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "pre-dispatch-policy")
    original_register = resource.register_fence

    def register_then_change_policy(*args, **kwargs):
        fence = original_register(*args, **kwargs)
        with database.transaction() as repositories:
            policy = repositories.policies.get_active_version("tenant-1", "sandbox")
            assert policy is not None
            changed = policy.model_copy(update={"content_hash": "sha256:changed-policy"})
            repositories.connection.execute(
                "UPDATE policy_versions SET content_hash = ?, payload_json = ? WHERE policy_version_id = ?",
                (changed.content_hash, changed.model_dump_json(), changed.version_id),
            )
        return fence

    resource.register_fence = register_then_change_policy  # type: ignore[method-assign]
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    try:
        outcome = gateway.execute(
            ExecutionRequest(
                action_id=result.action.action_id,
                decision_id=result.decision.decision_id,
                expected_fingerprint=result.action.action_fingerprint,
                execution_idempotency_key="execution-pre-dispatch-policy",
            ),
            credential_id="credential-1",
        )
    finally:
        resource.register_fence = original_register  # type: ignore[method-assign]

    assert outcome.disposition == "POLICY_SNAPSHOT_STALE"
    assert outcome.operation_occurred is False
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_revalidates_approval_eligibility_and_current_credential(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-approval-eligibility.sqlite", requires_approval=True)
    resource = MockDocumentStore(tmp_path / "resource-approval-eligibility.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "approval-eligibility")
    assert result.approval is not None
    approver = Principal(
        principal_id="approver-1",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
    )
    approver_credential = Credential(
        credential_id="approver-credential-1",
        principal_id=approver.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="approver-hash",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    approved = result.approval.model_copy(
        update={
            "state": ApprovalState.APPROVED,
            "approver_principal_id": approver.principal_id,
            "approver_principal_type": "HUMAN",
            "decided_at": NOW,
        }
    )
    with database.transaction() as repositories:
        repositories.principals.insert(approver)
        repositories.credentials.insert(approver_credential)
        repositories.connection.execute(
            "UPDATE approvals SET state = ?, payload_json = ? WHERE approval_id = ?",
            (approved.state, approved.model_dump_json(), approved.approval_id),
        )
        repositories.connection.execute(
            "UPDATE credentials SET payload_json = ? WHERE credential_id = ?",
            (
                approver_credential.model_copy(update={"status": CredentialStatus.REVOKED}).model_dump_json(),
                approver_credential.credential_id,
            ),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            approval_id=result.approval.approval_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-approval-eligibility",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "APPROVAL_NOT_ELIGIBLE"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_executes_only_with_current_eligible_human_approval(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-approval-valid.sqlite", requires_approval=True)
    resource = MockDocumentStore(tmp_path / "resource-approval-valid.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "approval-valid")
    assert result.approval is not None
    approver = Principal(
        principal_id="approver-valid",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
    )
    approver_credential = Credential(
        credential_id="approver-valid-credential",
        principal_id=approver.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="approver-valid-hash",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    approved = result.approval.model_copy(
        update={
            "state": ApprovalState.APPROVED,
            "approver_principal_id": approver.principal_id,
            "approver_principal_type": PrincipalType.HUMAN.value,
            "decided_at": NOW,
        }
    )
    with database.transaction() as repositories:
        repositories.principals.insert(approver)
        repositories.credentials.insert(approver_credential)
        repositories.connection.execute(
            "UPDATE approvals SET state = ?, payload_json = ? WHERE approval_id = ?",
            (approved.state, approved.model_dump_json(), approved.approval_id),
        )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            approval_id=result.approval.approval_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-approval-valid",
        ),
        credential_id="credential-1",
    )
    assert outcome.state == ExecutionState.SUCCEEDED, outcome.disposition
    assert outcome.operation_occurred is True
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    database.close()
    resource.close()


def test_gateway_rejects_forged_credential_and_fingerprint(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-forged-context.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-forged-context.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "forged-context")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())

    forged_principal = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-forged-principal",
        ),
        credential_id="forged-credential",
    )
    forged_action = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint="sha256:forged",
            execution_idempotency_key="execution-forged-action",
        ),
        credential_id="credential-1",
    )

    assert forged_principal.disposition == "UNKNOWN_CREDENTIAL"
    assert forged_action.disposition == "ACTION_FINGERPRINT_MISMATCH"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_concurrent_gateway_claims_for_same_key_create_one_attempt(tmp_path: Path) -> None:
    path = tmp_path / "gateway-concurrent.sqlite"
    seed_database = seed(path)
    result = evaluated_action(seed_database, "concurrent")
    seed_database.close()
    resource = MockDocumentStore(tmp_path / "resource-concurrent.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    first_database = SQLiteDatabase(path)
    second_database = SQLiteDatabase(path)
    first_gateway = ExecutionGateway(first_database, resource, worker_id="worker-1", clock=MutableClock())
    second_gateway = ExecutionGateway(second_database, resource, worker_id="worker-2", clock=MutableClock())
    execution_request = ExecutionRequest(
        action_id=result.action.action_id,
        decision_id=result.decision.decision_id,
        expected_fingerprint=result.action.action_fingerprint,
        execution_idempotency_key="execution-concurrent",
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                lambda gateway: gateway.execute(execution_request, credential_id="credential-1"),
                (first_gateway, second_gateway),
            )
        )

    assert len({outcome.execution_attempt_id for outcome in outcomes}) == 1
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    first_database.close()
    second_database.close()
    resource.close()


def test_gateway_returns_conflict_for_same_key_with_different_action_binding(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-idempotency-conflict.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-idempotency-conflict.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    first_evaluated = evaluated_action(database, "idempotency-first")
    second_evaluated = EvaluationService(database, clock=MutableClock()).evaluate(
        request("idempotency-second").model_copy(update={"arguments": {"content": {"state": "OTHER"}}})
    )
    assert second_evaluated.action is not None and second_evaluated.decision is not None
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    first = gateway.execute(
        ExecutionRequest(
            action_id=first_evaluated.action.action_id,
            decision_id=first_evaluated.decision.decision_id,
            expected_fingerprint=first_evaluated.action.action_fingerprint,
            execution_idempotency_key="shared-execution-key",
        ),
        credential_id="credential-1",
    )
    conflict = gateway.execute(
        ExecutionRequest(
            action_id=second_evaluated.action.action_id,
            decision_id=second_evaluated.decision.decision_id,
            expected_fingerprint=second_evaluated.action.action_fingerprint,
            execution_idempotency_key="shared-execution-key",
        ),
        credential_id="credential-1",
    )
    assert first.state == ExecutionState.SUCCEEDED
    assert conflict.disposition == "IDEMPOTENCY_CONFLICT"
    assert conflict.execution_attempt_id is None
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    database.close()
    resource.close()


def test_gateway_different_execution_key_cannot_reuse_consumed_decision(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-consumed-decision.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-consumed-decision.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "consumed-decision")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    first = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-key-one",
        ),
        credential_id="credential-1",
    )
    second = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-key-two",
        ),
        credential_id="credential-1",
    )
    assert first.state == ExecutionState.SUCCEEDED
    assert second.disposition == "DECISION_STALE"
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    database.close()
    resource.close()


def test_direct_document_store_call_without_gateway_fence_is_rejected(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-bypass.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = resource.apply_update(
        identity(),
        content={"state": "BYPASS"},
        expected_version=1,
        invocation_token="forged-invocation",
        fence_token="forged-fence",
        fencing_epoch=1,
    )
    assert result.status == "REJECTED_REVOKED"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    resource.close()


def test_document_store_rejects_paused_worker_after_lease_expiry(tmp_path: Path) -> None:
    clock = MutableClock()
    resource = MockDocumentStore(tmp_path / "resource-fence.sqlite", clock=clock)
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-1",
        worker_id="worker-1",
        invocation_token="invocation-1",
        fence_token="fence-1",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    clock.now = NOW + timedelta(seconds=6)

    result = resource.apply_update(
        identity(),
        content={"state": "STALE"},
        expected_version=1,
        invocation_token="invocation-1",
        fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )

    assert result.status == "REJECTED_EXPIRED"
    assert result.operation_occurred is False
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    resource.close()


def test_document_store_same_token_deduplicates_after_success(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-dedupe.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-1",
        worker_id="worker-1",
        invocation_token="invocation-1",
        fence_token="fence-1",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    first = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-1", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    second = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-1", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert first.status == "APPLIED"
    assert second.status == "APPLIED"
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    resource.close()


def test_resource_documents_fences_and_receipts_survive_store_reopen(tmp_path: Path) -> None:
    path = tmp_path / "resource-reopen.sqlite"
    resource = MockDocumentStore(path, clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(), execution_attempt_id="attempt-reopen", worker_id="worker-reopen",
        invocation_token="invocation-reopen", fence_token="fence-reopen",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    applied = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-reopen", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert applied.status == "APPLIED"
    resource.close()

    reopened = MockDocumentStore(path, clock=MutableClock())
    assert reopened.read_document(identity()) == (2, {"state": "UPDATED"})
    assert reopened.receipt("invocation-reopen").status == "APPLIED"
    assert reopened.fence_status("fence-reopen") == "ACTIVE"
    reopened.close()


def test_document_store_rejects_same_token_with_mismatched_binding(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-binding.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-binding",
        worker_id="worker-binding",
        invocation_token="invocation-binding",
        fence_token="fence-binding",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    first = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-binding", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    second = resource.apply_update(
        identity(), content={"state": "DIFFERENT"}, expected_version=1,
        invocation_token="invocation-binding", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert first.status == "APPLIED"
    assert second.status == "REJECTED_INVOCATION_BINDING"
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    resource.close()


def test_document_store_clock_rollback_fails_closed_with_rejection_receipt(tmp_path: Path) -> None:
    clock = MutableClock()
    resource = MockDocumentStore(tmp_path / "resource-clock.sqlite", clock=clock)
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-clock",
        worker_id="worker-clock",
        invocation_token="invocation-clock",
        fence_token="fence-clock",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    clock.now = NOW - timedelta(seconds=1)
    result = resource.apply_update(
        identity(),
        content={"state": "UNTRUSTED"},
        expected_version=1,
        invocation_token="invocation-clock",
        fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert result.status == "REJECTED_CLOCK_UNTRUSTED"
    assert result.operation_occurred is False
    assert resource.receipt("invocation-clock").status == "REJECTED_CLOCK_UNTRUSTED"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    resource.close()


def test_recovery_and_document_update_are_serialized(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-race.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-race",
        worker_id="worker-race",
        invocation_token="invocation-race",
        fence_token="fence-race",
        lease_expires_at=NOW + timedelta(seconds=5),
    )

    def update() -> object:
        return resource.apply_update(
            identity(),
            content={"state": "UPDATED"},
            expected_version=1,
            invocation_token="invocation-race",
            fence_token=fence.fence_token,
            fencing_epoch=fence.fencing_epoch,
        )

    def recover() -> bool:
        return resource.revoke_fence(fence.fence_token)

    with ThreadPoolExecutor(max_workers=2) as executor:
        update_result, revoked = list(executor.map(lambda function: function(), (update, recover)))

    assert revoked is True
    assert update_result.status in {"APPLIED", "REJECTED_REVOKED"}
    if update_result.status == "APPLIED":
        assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    else:
        assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    resource.close()


def test_audit_persistence_failure_blocks_document_invocation(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-audit-failure.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-audit-failure.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    result = evaluated_action(database, "audit-failure")
    failures = 0

    def fail_once() -> None:
        nonlocal failures
        if failures == 0:
            failures += 1
            raise RuntimeError("audit persistence failure")

    database.before_commit = fail_once
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=result.action.action_id,
            decision_id=result.decision.decision_id,
            expected_fingerprint=result.action.action_fingerprint,
            execution_idempotency_key="execution-audit-failure",
        ),
        credential_id="credential-1",
    )
    assert outcome.operation_occurred is None
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_recovery_after_worker_crash_before_adapter_invocation(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-recovery.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-recovery.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "recovery")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    execution_request = ExecutionRequest(
        action_id=evaluated.action.action_id,
        decision_id=evaluated.decision.decision_id,
        expected_fingerprint=evaluated.action.action_fingerprint,
        execution_idempotency_key="execution-recovery",
    )
    claimed = gateway._claim(
        execution_request,
        credential_id="credential-1",
        now=NOW,
        claim_token="claim-recovery",
    )
    assert not isinstance(claimed, ExecutionResult)
    fence = resource.register_fence(
        identity(),
        execution_attempt_id=claimed.execution.execution_attempt_id,
        worker_id="worker-1",
        invocation_token=claimed.execution.invocation_token,
        fence_token="claim-recovery",
        lease_expires_at=claimed.execution.lease_expires_at,
    )
    gateway._record_fence_and_start(claimed.execution.execution_attempt_id, fence)

    recovered = gateway.recover(claimed.execution.execution_attempt_id)

    assert recovered.state.value == "FAILED"
    assert recovered.operation_occurred is False
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_recovery_preserves_unknown_when_resource_state_is_unavailable(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-recovery-unknown.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-recovery-unknown.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "recovery-unknown")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    execution_request = ExecutionRequest(
        action_id=evaluated.action.action_id,
        decision_id=evaluated.decision.decision_id,
        expected_fingerprint=evaluated.action.action_fingerprint,
        execution_idempotency_key="execution-recovery-unknown",
    )
    claimed = gateway._claim(
        execution_request,
        credential_id="credential-1",
        now=NOW,
        claim_token="claim-recovery-unknown",
    )
    assert not isinstance(claimed, ExecutionResult)
    fence = resource.register_fence(
        identity(),
        execution_attempt_id=claimed.execution.execution_attempt_id,
        worker_id="worker-1",
        invocation_token=claimed.execution.invocation_token,
        fence_token="claim-recovery-unknown",
        lease_expires_at=claimed.execution.lease_expires_at,
    )
    gateway._record_fence_and_start(claimed.execution.execution_attempt_id, fence)

    original_revoke = resource.revoke_fence
    resource.revoke_fence = lambda token: (_ for _ in ()).throw(ResourceStoreUnavailable("offline"))  # type: ignore[method-assign]
    try:
        recovered = gateway.recover(claimed.execution.execution_attempt_id)
        repeated = gateway.recover(claimed.execution.execution_attempt_id)
    finally:
        resource.revoke_fence = original_revoke  # type: ignore[method-assign]

    assert recovered.state.value == "OUTCOME_UNKNOWN"
    assert recovered.operation_occurred is None
    assert repeated.state.value == "OUTCOME_UNKNOWN"
    database.close()
    resource.close()


def test_recovery_resolves_unknown_from_applied_receipt(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-recovery-applied.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-recovery-applied.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "recovery-applied")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    claimed = gateway._claim(
        ExecutionRequest(
            action_id=evaluated.action.action_id,
            decision_id=evaluated.decision.decision_id,
            expected_fingerprint=evaluated.action.action_fingerprint,
            execution_idempotency_key="execution-recovery-applied",
        ),
        credential_id="credential-1",
        now=NOW,
        claim_token="claim-recovery-applied",
    )
    assert not isinstance(claimed, ExecutionResult)
    fence = resource.register_fence(
        identity(),
        execution_attempt_id=claimed.execution.execution_attempt_id,
        worker_id="worker-1",
        invocation_token=claimed.execution.invocation_token,
        fence_token="claim-recovery-applied",
        lease_expires_at=claimed.execution.lease_expires_at,
    )
    gateway._record_fence_and_start(claimed.execution.execution_attempt_id, fence)
    applied = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token=claimed.execution.invocation_token,
        fence_token=fence.fence_token, fencing_epoch=fence.fencing_epoch,
    )
    assert applied.status == "APPLIED"
    gateway._record_outcome(
        claimed.execution.execution_attempt_id,
        ExecutionState.OUTCOME_UNKNOWN,
        operation_occurred=None,
        error_reference="simulated-response-loss",
    )

    recovered = gateway.recover(claimed.execution.execution_attempt_id)
    repeated = gateway.recover(claimed.execution.execution_attempt_id)

    assert recovered.state == ExecutionState.SUCCEEDED
    assert recovered.operation_occurred is True
    assert repeated.reused_existing_attempt is True
    assert repeated.state == ExecutionState.SUCCEEDED
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    database.close()
    resource.close()


def test_recovery_resolves_unknown_from_definitive_rejection_receipt(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-recovery-rejected.sqlite")
    clock = MutableClock()
    resource = MockDocumentStore(tmp_path / "resource-recovery-rejected.sqlite", clock=clock)
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "recovery-rejected")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=clock)
    claimed = gateway._claim(
        ExecutionRequest(
            action_id=evaluated.action.action_id,
            decision_id=evaluated.decision.decision_id,
            expected_fingerprint=evaluated.action.action_fingerprint,
            execution_idempotency_key="execution-recovery-rejected",
        ),
        credential_id="credential-1",
        now=NOW,
        claim_token="claim-recovery-rejected",
    )
    assert not isinstance(claimed, ExecutionResult)
    fence = resource.register_fence(
        identity(),
        execution_attempt_id=claimed.execution.execution_attempt_id,
        worker_id="worker-1",
        invocation_token=claimed.execution.invocation_token,
        fence_token="claim-recovery-rejected",
        lease_expires_at=NOW + timedelta(seconds=1),
    )
    gateway._record_fence_and_start(claimed.execution.execution_attempt_id, fence)
    clock.now = NOW + timedelta(seconds=2)
    rejected = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token=claimed.execution.invocation_token,
        fence_token=fence.fence_token, fencing_epoch=fence.fencing_epoch,
    )
    assert rejected.status == "REJECTED_EXPIRED"
    assert resource.receipt(claimed.execution.invocation_token).status == "REJECTED_EXPIRED"
    assert resource.receipt(
        claimed.execution.invocation_token,
        identity=identity(),
        operation="update_document",
        expected_version=1,
        requested_content_hash=content_hash({"state": "UPDATED"}),
        fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    ).status == "REJECTED_EXPIRED"
    gateway._record_outcome(
        claimed.execution.execution_attempt_id,
        ExecutionState.OUTCOME_UNKNOWN,
        operation_occurred=None,
        error_reference="simulated-response-loss",
    )

    recovered = gateway.recover(claimed.execution.execution_attempt_id)

    assert recovered.state == ExecutionState.FAILED, recovered.disposition
    assert recovered.operation_occurred is False
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_resource_failure_during_receipt_lookup_preserves_persisted_unknown(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-receipt-failure.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-receipt-failure.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "receipt-failure")
    original_apply = resource.apply_update
    original_receipt = resource.receipt
    resource.apply_update = lambda *args, **kwargs: (_ for _ in ()).throw(  # type: ignore[method-assign]
        ResourceStoreUnavailable("resource unavailable")
    )
    resource.receipt = lambda *args, **kwargs: (_ for _ in ()).throw(  # type: ignore[method-assign]
        ResourceStoreUnavailable("receipt unavailable")
    )
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    try:
        outcome = gateway.execute(
            ExecutionRequest(
                action_id=evaluated.action.action_id,
                decision_id=evaluated.decision.decision_id,
                expected_fingerprint=evaluated.action.action_fingerprint,
                execution_idempotency_key="execution-receipt-failure",
            ),
            credential_id="credential-1",
        )
    finally:
        resource.apply_update = original_apply  # type: ignore[method-assign]
        resource.receipt = original_receipt  # type: ignore[method-assign]

    assert outcome.state == ExecutionState.OUTCOME_UNKNOWN
    assert outcome.operation_occurred is None
    with database.transaction() as repositories:
        attempt = repositories.executions.get(outcome.execution_attempt_id or "")
        assert attempt is not None
        assert attempt.state == ExecutionState.OUTCOME_UNKNOWN
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_invalid_gateway_clock_blocks_execution(tmp_path: Path) -> None:
    class InvalidClock(MutableClock):
        def monotonic(self) -> float:
            return float("nan")

    database = seed(tmp_path / "gateway-invalid-clock.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-invalid-clock.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "invalid-clock")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=InvalidClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=evaluated.action.action_id,
            decision_id=evaluated.decision.decision_id,
            expected_fingerprint=evaluated.action.action_fingerprint,
            execution_idempotency_key="execution-invalid-clock",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "EXECUTION_CLOCK_UNRELIABLE"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_gateway_monotonic_deadline_blocks_expired_claim_before_dispatch(tmp_path: Path) -> None:
    class ExpiringClock(MutableClock):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        def monotonic(self) -> float:
            self.calls += 1
            return 0.0 if self.calls == 1 else 10_000.0

    database = seed(tmp_path / "gateway-deadline.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-deadline.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "deadline")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=ExpiringClock())
    outcome = gateway.execute(
        ExecutionRequest(
            action_id=evaluated.action.action_id,
            decision_id=evaluated.decision.decision_id,
            expected_fingerprint=evaluated.action.action_fingerprint,
            execution_idempotency_key="execution-deadline",
        ),
        credential_id="credential-1",
    )
    assert outcome.disposition == "EXECUTION_PERSISTENCE_FAILED"
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_historical_unverified_attempt_is_not_authoritative_or_executable(tmp_path: Path) -> None:
    database = seed(tmp_path / "gateway-historical.sqlite")
    resource = MockDocumentStore(tmp_path / "resource-historical.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    evaluated = evaluated_action(database, "historical")
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=MutableClock())
    request_value = ExecutionRequest(
        action_id=evaluated.action.action_id,
        decision_id=evaluated.decision.decision_id,
        expected_fingerprint=evaluated.action.action_fingerprint,
        execution_idempotency_key="execution-historical",
    )
    claimed = gateway._claim(
        request_value,
        credential_id="credential-1",
        now=NOW,
        claim_token="claim-historical",
    )
    assert not isinstance(claimed, ExecutionResult)
    with database.transaction() as repositories:
        attempt = repositories.executions.get(claimed.execution.execution_attempt_id)
        assert attempt is not None
        historical = attempt.model_copy(update={"authorization_binding_status": "HISTORICAL_UNVERIFIED"})
        repositories.connection.execute(
            "UPDATE execution_attempts SET authorization_binding_status = ?, payload_json = ? WHERE execution_attempt_id = ?",
            (historical.authorization_binding_status, historical.model_dump_json(), historical.execution_attempt_id),
        )

    duplicate = gateway.execute(request_value, credential_id="credential-1")
    recovered = gateway.recover(claimed.execution.execution_attempt_id)

    assert duplicate.disposition == "HISTORICAL_UNVERIFIED"
    assert duplicate.state is None
    assert recovered.disposition == "HISTORICAL_UNVERIFIED"
    assert recovered.state is None
    assert resource.read_document(identity()) == (1, {"state": "ORIGINAL"})
    database.close()
    resource.close()


def test_resource_transaction_can_be_reused_after_unexpected_receipt_failure(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-transaction-reuse.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-transaction",
        worker_id="worker-transaction",
        invocation_token="invocation-transaction",
        fence_token="fence-transaction",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    original_insert = resource._insert_receipt
    failed = True

    def fail_once(*args, **kwargs):
        nonlocal failed
        if failed:
            failed = False
            raise RuntimeError("injected receipt failure")
        return original_insert(*args, **kwargs)

    resource._insert_receipt = fail_once  # type: ignore[method-assign]
    try:
        with pytest.raises(ResourceStoreUnavailable):
            resource.apply_update(
                identity(), content={"state": "UPDATED"}, expected_version=1,
                invocation_token="invocation-transaction", fence_token=fence.fence_token,
                fencing_epoch=fence.fencing_epoch,
            )
    finally:
        resource._insert_receipt = original_insert  # type: ignore[method-assign]
    retry = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-transaction", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert retry.status == "APPLIED"
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    resource.close()


def test_resource_rejects_malformed_content_without_poisoning_next_operation(tmp_path: Path) -> None:
    resource = MockDocumentStore(tmp_path / "resource-malformed.sqlite", clock=MutableClock())
    resource.seed_document(identity(), {"state": "ORIGINAL"})
    fence = resource.register_fence(
        identity(),
        execution_attempt_id="attempt-malformed",
        worker_id="worker-malformed",
        invocation_token="invocation-malformed",
        fence_token="fence-malformed",
        lease_expires_at=NOW + timedelta(seconds=5),
    )
    with pytest.raises(ResourceStoreError):
        resource.apply_update(
            identity(), content={"invalid": object()}, expected_version=1,
            invocation_token="invocation-malformed", fence_token=fence.fence_token,
            fencing_epoch=fence.fencing_epoch,
        )
    valid = resource.apply_update(
        identity(), content={"state": "UPDATED"}, expected_version=1,
        invocation_token="invocation-malformed", fence_token=fence.fence_token,
        fencing_epoch=fence.fencing_epoch,
    )
    assert valid.status == "APPLIED"
    assert resource.read_document(identity()) == (2, {"state": "UPDATED"})
    resource.close()
