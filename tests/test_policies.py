from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aegisai.control.policy_engine import evaluate_policies
from aegisai.domain.entities import ActionProposal, ApprovalRecord, DecisionRecord, ExecutionAttemptRecord, TaskRecord
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    CredentialType,
    DecisionApplicability,
    DecisionOutcome,
    ExecutionState,
    PrincipalType,
    RegistrationStatus,
    SideEffectClass,
)
from aegisai.domain.fingerprints import action_fingerprint, content_hash
from aegisai.domain.policies import (
    ApprovalAuthorityPolicy,
    OperationScope,
    PolicyDocument,
    PolicyActivation,
    PolicyEvaluationContext,
    PolicyRule,
    PolicyScope,
    PolicyVersion,
    ResourceScope,
)
from aegisai.domain.registrations import AgentRegistrationVersion, ToolOperationRegistrationVersion
from aegisai.domain.value_objects import ApprovalBinding, CanonicalAction, OperationSecurityProfile, ResourceIdentity
from aegisai.identity.models import Credential, Principal
from aegisai.identity.models import DelegationScope
from aegisai.storage.models import ScopedIdempotencyRecord
from aegisai.storage.errors import ActionFingerprintCollisionError, MigrationError
from aegisai.storage.sqlite import MIGRATIONS, SQLiteDatabase


NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)


def context(**updates: object) -> PolicyEvaluationContext:
    values: dict[str, object] = {
        "tenant_id": "tenant-1",
        "environment": "sandbox",
        "principal_type": PrincipalType.SERVICE,
        "agent_id": "agent-1",
        "tool_id": "records",
        "operation": "update",
        "resource_kind": "record",
    }
    values.update(updates)
    return PolicyEvaluationContext(**values)


def rule(
    rule_id: str,
    effect: DecisionOutcome,
    *,
    priority: int = 10,
    hard_deny: bool = False,
    **scope_updates: object,
) -> PolicyRule:
    scope_values: dict[str, object] = {
        "tenant_id": "tenant-1",
        "environment": "sandbox",
    }
    scope_values.update(scope_updates)
    return PolicyRule(
        rule_id=rule_id,
        effect=effect,
        priority=priority,
        hard_deny=hard_deny,
        scope=PolicyScope(**scope_values),
        reason_code=f"REASON_{rule_id.upper()}",
    )


def policy(*rules: PolicyRule, **updates: object) -> PolicyDocument:
    values: dict[str, object] = {
        "policy_id": "policy-1",
        "version_id": "policy-1-v1",
        "tenant_id": "tenant-1",
        "environment": "sandbox",
        "rules": rules,
    }
    values.update(updates)
    return PolicyDocument(**values)


def test_priority_wins_over_specificity_for_ordinary_rules() -> None:
    broad_allow = rule("broad-allow", DecisionOutcome.ALLOW, priority=100)
    narrow_deny = rule("narrow-deny", DecisionOutcome.DENY, priority=50, operation="update")
    result = evaluate_policies([policy(broad_allow, narrow_deny)], context())
    assert result.outcome == DecisionOutcome.ALLOW
    assert result.matched_rule_id == "broad-allow"

    broad_deny = rule("broad-deny", DecisionOutcome.DENY, priority=100)
    narrow_allow = rule("narrow-allow", DecisionOutcome.ALLOW, priority=50, operation="update")
    result = evaluate_policies([policy(broad_deny, narrow_allow)], context())
    assert result.outcome == DecisionOutcome.DENY
    assert result.matched_rule_id == "broad-deny"


def test_equal_priority_uses_specificity_then_denies_equal_specificity_conflicts() -> None:
    broad_allow = rule("broad-allow", DecisionOutcome.ALLOW, priority=10)
    narrow_deny = rule("narrow-deny", DecisionOutcome.DENY, priority=10, operation="update")
    result = evaluate_policies([policy(broad_allow, narrow_deny)], context())
    assert result.outcome == DecisionOutcome.DENY
    assert result.matched_rule_id == "narrow-deny"

    conflict = evaluate_policies(
        [
            policy(
                rule("allow", DecisionOutcome.ALLOW, priority=10, operation="update"),
                rule("deny", DecisionOutcome.DENY, priority=10, operation="update"),
            )
        ],
        context(),
    )
    assert conflict.outcome == DecisionOutcome.DENY
    assert conflict.reason_code == "ORDINARY_POLICY_CONFLICT"
    assert conflict.matched_rule_id is None


def test_hard_deny_dominates_priority_and_specificity() -> None:
    result = evaluate_policies(
        [
            policy(
                rule("high-allow", DecisionOutcome.ALLOW, priority=100, operation="update"),
                rule("hard-deny", DecisionOutcome.DENY, priority=1, hard_deny=True),
            )
        ],
        context(),
    )
    assert result.outcome == DecisionOutcome.DENY
    assert result.matched_rule_id == "hard-deny"


def test_policy_scope_is_tenant_and_environment_applicability_not_specificity() -> None:
    outside = policy(
        rule("production-allow", DecisionOutcome.ALLOW, tenant_id="tenant-1", environment="production"),
        environment="production",
    )
    result = evaluate_policies([outside], context())
    assert result.outcome == DecisionOutcome.DEFER
    assert result.reason_code == "NO_APPLICABLE_POLICY"


def test_malformed_or_unresolved_policy_never_allows() -> None:
    assert evaluate_policies(None, context()).outcome == DecisionOutcome.DEFER
    malformed = evaluate_policies([{"policy_id": "broken"}], context())
    assert malformed.outcome == DecisionOutcome.DEFER
    assert malformed.reason_code == "POLICY_MALFORMED"


def test_delegation_scope_is_exact_and_rejects_wildcards() -> None:
    requested = DelegationScope(
        tenant_id="tenant-1",
        environment="sandbox",
        task_id="task-1",
        operation="update",
        resource_kind="record",
        resource_id="record-1",
    )
    assert requested == requested.model_copy()
    assert requested.model_copy(update={"operation": "delete"}) != requested
    with pytest.raises(ValueError, match="wildcard"):
        DelegationScope(
            tenant_id="tenant-1",
            environment="sandbox",
            task_id="task-1",
            operation="*",
            resource_kind="record",
            resource_id="record-1",
        )


def test_approval_authority_scopes_are_structured_and_exact() -> None:
    operation = OperationScope(tool_id="records", operation="update")
    resource = ResourceScope(kind="record", canonical_id="record-1")
    policy = ApprovalAuthorityPolicy(
        authority_policy_id="authority-1",
        authority_policy_version_id="authority-v1",
        tenant_id="tenant-1",
        environment="sandbox",
        operation_scope=operation,
        resource_scope=resource,
        content_hash="authority-hash",
        created_at=NOW,
    )
    assert policy.applies_to(
        tenant_id="tenant-1",
        environment="sandbox",
        tool_id="records",
        operation="update",
        resource_kind="record",
        resource_id="record-1",
    )
    assert not policy.applies_to(
        tenant_id="tenant-1",
        environment="sandbox",
        tool_id="records",
        operation="update",
        resource_kind="record",
        resource_id="record-2",
    )
    with pytest.raises(ValueError, match="wildcard"):
        OperationScope(tool_id="records", operation="*")
    with pytest.raises(ValueError, match="surrounding whitespace"):
        ResourceScope(kind=" record", canonical_id="record-1")


def test_migration_2_preserves_existing_records_without_reclassification(tmp_path: Path) -> None:
    path = tmp_path / "legacy.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(MIGRATIONS[1])
    connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (1, ?)", (NOW.isoformat(),))
    connection.execute(
        """
        INSERT INTO idempotency_records(
            principal_id, tenant_id, endpoint, idempotency_key, request_hash,
            result_type, result_id, created_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("acting-1", "tenant-1", "/actions/evaluate", "key-1", "hash-1", "action", "action-1", NOW.isoformat(), None),
    )
    connection.commit()
    connection.close()

    database = SQLiteDatabase(path)
    legacy = database._connection.execute("SELECT COUNT(*) FROM idempotency_records_legacy").fetchone()[0]
    scoped = database._connection.execute("SELECT COUNT(*) FROM idempotency_records").fetchone()[0]
    assert legacy == 1
    assert scoped == 0
    with database.transaction() as repositories:
        assert repositories.idempotency.get("acting-1", "tenant-1", "/actions/evaluate", "key-1") is not None
        assert repositories.idempotency.get_scoped(
            ScopedIdempotencyRecord(
                acting_principal_id="acting-1",
                subject_principal_id="subject-1",
                tenant_id="tenant-1",
                environment="sandbox",
                task_id="task-1",
                operation="update",
                endpoint="/actions/evaluate",
                key="key-1",
                request_hash="hash-1",
                result_type="action",
                result_id="action-1",
                created_at=NOW,
            )
        ) is None
    database.close()


def scoped_record(*, task_id: str, result_id: str) -> ScopedIdempotencyRecord:
    return ScopedIdempotencyRecord(
        acting_principal_id="acting-1",
        subject_principal_id="subject-1",
        tenant_id="tenant-1",
        environment="sandbox",
        task_id=task_id,
        operation="update",
        endpoint="/actions/evaluate",
        key="same-key",
        request_hash=f"hash-{task_id}",
        result_type="action",
        result_id=result_id,
        created_at=NOW,
    )


def test_scoped_idempotency_does_not_merge_workflows(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "scoped.sqlite")
    first = scoped_record(task_id="task-1", result_id="action-1")
    second = scoped_record(task_id="task-2", result_id="action-2")
    with database.transaction() as repositories:
        assert repositories.idempotency.get_or_create_scoped(first) == first
        assert repositories.idempotency.get_or_create_scoped(second) == second
        assert repositories.idempotency.get_scoped(first) == first
        assert repositories.idempotency.get_scoped(second) == second
    database.close()


def make_policy_version(version_id: str) -> PolicyVersion:
    document = policy(rule("allow", DecisionOutcome.ALLOW))
    return PolicyVersion(
        policy_id=document.policy_id,
        version_id=version_id,
        tenant_id=document.tenant_id,
        environment=document.environment,
        content_hash=content_hash(document),
        document=document.model_copy(update={"version_id": version_id}),
        created_at=NOW,
        created_by="admin-1",
    )


def test_concurrent_policy_activation_allocates_distinct_sequences(tmp_path: Path) -> None:
    path = tmp_path / "policy-concurrency.sqlite"
    seed = SQLiteDatabase(path)
    version = make_policy_version("policy-v1")
    with seed.transaction() as repositories:
        repositories.policies.insert_version(version)
    seed.close()

    def activate(activation_id: str) -> int:
        database = SQLiteDatabase(path)
        try:
            with database.transaction() as repositories:
                return repositories.policies.activate(
                    activation_id=activation_id,
                    policy_version_id=version.version_id,
                    tenant_id="tenant-1",
                    environment="sandbox",
                    activated_at=NOW,
                    activated_by="admin-1",
                ).activation_sequence
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        sequences = sorted(executor.map(activate, ("activation-1", "activation-2")))
    assert sequences == [1, 2]


def make_populated_version_two_database(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.executescript(MIGRATIONS[1])
    connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (1, ?)", (NOW.isoformat(),))

    subject = Principal(
        principal_id="subject-1",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
    )
    credential = Credential(
        credential_id="credential-1",
        principal_id=subject.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="credential-hash",
        scopes=frozenset({"evaluate:records"}),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    task = TaskRecord(
        task_id="task-1",
        subject_principal_id=subject.principal_id,
        session_id="session-1",
        agent_registration_version_id="agent-v1",
        original_request="Update record-1",
        objective="Update record-1",
        tenant_id="tenant-1",
        environment="sandbox",
        created_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    agent = AgentRegistrationVersion(
        agent_id="agent-1",
        version_id="agent-v1",
        software_reference="agent@1",
        tool_operation_version_ids=frozenset({"tool-v1"}),
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    profile = OperationSecurityProfile(
        profile_id="profile-v1",
        requires_resource_preconditions=False,
        side_effect_class=SideEffectClass.READ_ONLY,
    )
    tool = ToolOperationRegistrationVersion(
        tool_id="records",
        operation="update",
        version_id="tool-v1",
        adapter_id="mock-records",
        adapter_capability_version="1",
        operation_security_profile=profile,
        side_effect_class=SideEffectClass.READ_ONLY,
        status=RegistrationStatus.ACTIVE,
        effective_from=NOW - timedelta(minutes=1),
    )
    canonical_one = CanonicalAction(
        subject_principal_id=subject.principal_id,
        tenant_id="tenant-1",
        environment="sandbox",
        task_id=task.task_id,
        agent_registration_version_id=agent.version_id,
        tool_operation_registration_version_id=tool.version_id,
        operation="update",
        resource=ResourceIdentity(kind="record", canonical_id="record-1"),
        arguments={"value": "historical"},
    )
    action_one = ActionProposal(
        action_id="action-1",
        request_id="request-1",
        canonical_action=canonical_one,
        action_fingerprint=action_fingerprint(canonical_one),
        state=ActionState.SUCCEEDED,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
        evaluation_started_at_utc=NOW,
        effective_expiry_utc=NOW + timedelta(minutes=5),
        authorization_binding_hash="binding-1",
    )
    decision_one = DecisionRecord(
        decision_id="decision-1",
        action_id=action_one.action_id,
        action_fingerprint=action_one.action_fingerprint,
        outcome=DecisionOutcome.ALLOW,
        applicability=DecisionApplicability.CONSUMED,
        disposition="ALLOWED_ALL_MANDATORY_CHECKS_PASSED",
        policy_snapshot_hash="policy-hash-1",
        registration_snapshot_hash="registration-hash-1",
        created_at=NOW,
        expires_at=action_one.expires_at,
        evaluation_started_at_utc=NOW,
        effective_expiry_utc=NOW + timedelta(minutes=5),
        authorization_binding_hash="binding-1",
    )
    canonical_two = canonical_one.model_copy(
        update={"resource": ResourceIdentity(kind="record", canonical_id="record-2")}
    )
    action_two = ActionProposal(
        action_id="action-2",
        request_id="request-2",
        canonical_action=canonical_two,
        action_fingerprint=action_fingerprint(canonical_two),
        state=ActionState.PENDING_APPROVAL,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
        evaluation_started_at_utc=NOW,
        effective_expiry_utc=NOW + timedelta(minutes=5),
        authorization_binding_hash="binding-2",
    )
    decision_two = DecisionRecord(
        decision_id="decision-2",
        action_id=action_two.action_id,
        action_fingerprint=action_two.action_fingerprint,
        outcome=DecisionOutcome.REQUIRE_APPROVAL,
        applicability=DecisionApplicability.APPLICABLE,
        disposition="APPROVAL_REQUIRED",
        policy_snapshot_hash="policy-hash-1",
        registration_snapshot_hash="registration-hash-1",
        created_at=NOW,
        expires_at=action_two.expires_at,
        evaluation_started_at_utc=NOW,
        effective_expiry_utc=NOW + timedelta(minutes=5),
        authorization_binding_hash="binding-2",
    )
    approval_two = ApprovalRecord(
        approval_id="approval-2",
        binding=ApprovalBinding(
            action_id=action_two.action_id,
            action_fingerprint=action_two.action_fingerprint,
            subject_principal_id=subject.principal_id,
            policy_snapshot_hash=decision_two.policy_snapshot_hash,
            authority_policy_version_id="authority-v1",
            expires_at=action_two.effective_expiry_utc,
        ),
        state=ApprovalState.PENDING,
        authority_policy_version_id="authority-v1",
        created_at=NOW,
    )
    execution = ExecutionAttemptRecord(
        execution_id="execution-1",
        execution_attempt_id="attempt-1",
        action_id=action_one.action_id,
        decision_id=decision_one.decision_id,
        subject_principal_id=subject.principal_id,
        acting_principal_id=subject.principal_id,
        execution_worker_principal_id="worker-1",
        action_fingerprint=action_one.action_fingerprint,
        execution_idempotency_key="execution-key-1",
        invocation_token="invocation-token-1",
        state=ExecutionState.SUCCEEDED,
        created_at=NOW,
    )
    policy_version = make_policy_version("policy-v1")
    policy_activation = PolicyActivation(
        activation_id="activation-1",
        policy_version_id=policy_version.version_id,
        tenant_id=policy_version.tenant_id,
        environment=policy_version.environment,
        activation_sequence=1,
        activated_at=NOW,
        activated_by="admin-1",
    )
    audit = {
        "event_id": "event-1",
        "stream_id": action_one.action_id,
        "event_type": "ACTION_PROPOSED",
        "actor_principal_id": subject.principal_id,
        "subject_principal_id": subject.principal_id,
        "occurred_at": NOW.isoformat(),
        "durable_sequence": 1,
        "previous_event_hash": None,
        "event_hash": "event-hash-1",
        "payload_json": '{"state":"AUTHORIZED"}',
    }
    connection.execute("INSERT INTO principals(principal_id, payload_json) VALUES (?, ?)", (subject.principal_id, subject.model_dump_json()))
    connection.execute(
        "INSERT INTO credentials(credential_id, principal_id, status, payload_json) VALUES (?, ?, ?, ?)",
        (credential.credential_id, credential.principal_id, credential.status, credential.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO tasks(task_id, subject_principal_id, tenant_id, environment, payload_json) VALUES (?, ?, ?, ?, ?)",
        (task.task_id, task.subject_principal_id, task.tenant_id, task.environment, task.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO agent_registration_versions(version_id, agent_id, status, content_hash, payload_json) VALUES (?, ?, ?, ?, ?)",
        (agent.version_id, agent.agent_id, agent.status, agent.content_hash, agent.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO tool_operation_registration_versions(version_id, tool_id, operation, status, adapter_capability_version, content_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (tool.version_id, tool.tool_id, tool.operation, tool.status, tool.adapter_capability_version, tool.content_hash, tool.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO actions(action_id, action_fingerprint, state, expires_at, payload_json) VALUES (?, ?, ?, ?, ?)",
        (action_one.action_id, action_one.action_fingerprint, action_one.state, action_one.expires_at.isoformat(), action_one.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO decisions(decision_id, action_id, action_fingerprint, applicability, expires_at, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
        (decision_one.decision_id, decision_one.action_id, decision_one.action_fingerprint, decision_one.applicability, decision_one.expires_at.isoformat(), decision_one.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO approvals(approval_id, action_id, action_fingerprint, state, expires_at, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
        (approval_two.approval_id, approval_two.binding.action_id, approval_two.binding.action_fingerprint, approval_two.state, approval_two.binding.expires_at.isoformat(), approval_two.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO execution_attempts(execution_attempt_id, execution_id, action_id, decision_id, principal_id, execution_idempotency_key, action_fingerprint, state, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (execution.execution_attempt_id, execution.execution_id, execution.action_id, execution.decision_id, execution.subject_principal_id, execution.execution_idempotency_key, execution.action_fingerprint, execution.state, execution.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO idempotency_records(principal_id, tenant_id, endpoint, idempotency_key, request_hash, result_type, result_id, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (subject.principal_id, subject.tenant_id, "/actions/evaluate", "key-1", "request-hash-1", "action", action_one.action_id, NOW.isoformat(), (NOW + timedelta(minutes=5)).isoformat()),
    )
    connection.execute(
        "INSERT INTO audit_events(event_id, stream_id, event_type, actor_principal_id, subject_principal_id, occurred_at, durable_sequence, previous_event_hash, event_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(audit.values()),
    )
    connection.commit()
    connection.executescript(MIGRATIONS[2])
    connection.execute(
        "INSERT INTO policy_versions(policy_version_id, policy_id, tenant_id, environment, content_hash, created_at, created_by, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (policy_version.version_id, policy_version.policy_id, policy_version.tenant_id, policy_version.environment, policy_version.content_hash, policy_version.created_at.isoformat(), policy_version.created_by, policy_version.model_dump_json()),
    )
    connection.execute(
        "INSERT INTO policy_activations(activation_id, policy_version_id, tenant_id, environment, activation_sequence, activated_at, activated_by, predecessor_version_id, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (policy_activation.activation_id, policy_activation.policy_version_id, policy_activation.tenant_id, policy_activation.environment, policy_activation.activation_sequence, policy_activation.activated_at.isoformat(), policy_activation.activated_by, policy_activation.predecessor_version_id, policy_activation.model_dump_json()),
    )
    connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (2, ?)", (NOW.isoformat(),))
    connection.commit()
    connection.close()


def test_migration_three_preserves_populated_version_two_database(tmp_path: Path) -> None:
    path = tmp_path / "populated-v2.sqlite"
    make_populated_version_two_database(path)
    database = SQLiteDatabase(path)
    assert database._connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 4
    with database.transaction() as repositories:
        principal = repositories.principals.get("subject-1")
        credential = repositories.credentials.get("credential-1")
        task = repositories.tasks.get("task-1")
        agent = repositories.registrations.get_agent("agent-v1")
        tool = repositories.registrations.get_tool("tool-v1")
        action = repositories.actions.get("action-1")
        decision = repositories.decisions.get("decision-1")
        approval = repositories.approvals.get("approval-2")
        execution = repositories.executions.get("attempt-1")
        legacy_idempotency = repositories.idempotency.get(
            "subject-1", "tenant-1", "/actions/evaluate", "key-1"
        )
        audit = repositories.audit.list_stream("action-1")
        active_policy = repositories.policies.get_active_version("tenant-1", "sandbox")
    assert principal is not None and principal.tenant_id == "tenant-1"
    assert credential is not None and credential.principal_id == principal.principal_id
    assert task is not None and task.agent_registration_version_id == agent.version_id
    assert agent is not None and agent.status == RegistrationStatus.ACTIVE
    assert tool is not None and tool.tool_id == "records"
    assert action is not None and action.action_fingerprint == action_fingerprint(action.canonical_action)
    assert decision is not None and decision.action_id == action.action_id
    assert approval is not None and approval.binding.action_id == "action-2"
    assert execution is not None and execution.decision_id == decision.decision_id
    assert legacy_idempotency is not None and legacy_idempotency.result_id == action.action_id
    assert len(audit) == 1 and audit[0].event_hash == "event-hash-1"
    assert database._connection.execute(
        "SELECT authorization_binding_status FROM execution_attempts WHERE execution_attempt_id = ?",
        ("attempt-1",),
    ).fetchone()[0] == "HISTORICAL_UNVERIFIED"
    assert active_policy is not None and active_policy.version_id == "policy-v1"
    with database.transaction() as repositories:
        with pytest.raises(ActionFingerprintCollisionError):
            repositories.actions.insert(action.model_copy(update={"action_id": "duplicate-action"}))
    database.close()


def test_migration_three_failure_rolls_back_and_reopens_cleanly(tmp_path: Path) -> None:
    path = tmp_path / "migration-failure.sqlite"
    make_populated_version_two_database(path)
    original = MIGRATIONS[3]
    MIGRATIONS[3] = original + "\nALTER TABLE principals ADD COLUMN row_version INTEGER;"
    try:
        with pytest.raises(MigrationError):
            SQLiteDatabase(path)
    finally:
        MIGRATIONS[3] = original
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 2
    columns = {row[1] for row in connection.execute("PRAGMA table_info(principals)").fetchall()}
    assert "row_version" not in columns
    assert connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'approval_authority_policy_versions'"
    ).fetchone() is None
    connection.close()
    reopened = SQLiteDatabase(path)
    assert reopened._connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 4
    reopened.close()


def test_migration_four_failure_rolls_back_and_reopens_cleanly(tmp_path: Path) -> None:
    path = tmp_path / "migration-four-failure.sqlite"
    make_populated_version_two_database(path)
    original = MIGRATIONS[4]
    MIGRATIONS[4] = original + "\nALTER TABLE execution_attempts ADD COLUMN invocation_token TEXT;"
    try:
        with pytest.raises(MigrationError):
            SQLiteDatabase(path)
    finally:
        MIGRATIONS[4] = original
    connection = sqlite3.connect(path)
    assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 3
    columns = {row[1] for row in connection.execute("PRAGMA table_info(execution_attempts)").fetchall()}
    assert "invocation_token" not in columns
    connection.close()
    reopened = SQLiteDatabase(path)
    assert reopened._connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 4
    reopened.close()
