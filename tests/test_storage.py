from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aegisai.domain.entities import (
    ActionProposal,
    ApprovalRecord,
    DecisionRecord,
    ExecutionAttemptRecord,
)
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    DecisionApplicability,
    DecisionOutcome,
    ExecutionState,
    TaskState,
)
from aegisai.domain.fingerprints import action_fingerprint, audit_event_hash, content_hash
from aegisai.domain.value_objects import ApprovalBinding, CanonicalAction, ResourceIdentity
from aegisai.storage.errors import (
    AuthorizationPersistenceError,
    IdempotencyConflictError,
    PersistenceError,
    StaleUpdateError,
    UniqueConstraintError,
)
from aegisai.storage.models import AuditEventRecord, IdempotencyRecord
from aegisai.storage.sqlite import SQLiteDatabase


NOW = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)


def make_action(*, state: ActionState = ActionState.AUTHORIZED) -> ActionProposal:
    canonical = CanonicalAction(
        subject_principal_id="subject-1",
        tenant_id="tenant-1",
        environment="sandbox",
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="tool-v1",
        operation="update_record",
        resource=ResourceIdentity(kind="mock-record", canonical_id="record-1"),
        arguments={"value": "safe"},
    )
    return ActionProposal(
        action_id="action-1",
        request_id="request-1",
        canonical_action=canonical,
        action_fingerprint=action_fingerprint(canonical),
        state=state,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def make_decision(action: ActionProposal, outcome: DecisionOutcome = DecisionOutcome.ALLOW) -> DecisionRecord:
    return DecisionRecord(
        decision_id="decision-1",
        action_id=action.action_id,
        action_fingerprint=action.action_fingerprint,
        outcome=outcome,
        applicability=DecisionApplicability.APPLICABLE,
        disposition="ALLOWED_ALL_MANDATORY_CHECKS_PASSED",
        policy_snapshot_hash="policy-snapshot-1",
        registration_snapshot_hash="registration-snapshot-1",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def make_approval(action: ActionProposal, state: ApprovalState = ApprovalState.APPROVED) -> ApprovalRecord:
    return ApprovalRecord(
        approval_id="approval-1",
        binding=ApprovalBinding(
            action_id=action.action_id,
            action_fingerprint=action.action_fingerprint,
            subject_principal_id="subject-1",
            policy_snapshot_hash="policy-snapshot-1",
            authority_policy_version_id="approval-policy-1",
            expires_at=action.expires_at,
        ),
        state=state,
        approver_principal_id="approver-1",
        approver_principal_type="HUMAN",
        authority_policy_version_id="approval-policy-1",
        created_at=NOW,
    )


def make_execution(action: ActionProposal, decision: DecisionRecord) -> ExecutionAttemptRecord:
    return ExecutionAttemptRecord(
        execution_id="execution-1",
        execution_attempt_id="attempt-1",
        action_id=action.action_id,
        decision_id=decision.decision_id,
        subject_principal_id="subject-1",
        acting_principal_id="agent-1",
        execution_worker_principal_id="worker-1",
        action_fingerprint=action.action_fingerprint,
        execution_idempotency_key="execution-key-1",
        invocation_token="invocation-token-1",
        created_at=NOW,
    )


def make_idempotency(result_id: str = "action-1", request_hash: str = "request-hash") -> IdempotencyRecord:
    return IdempotencyRecord(
        principal_id="principal-1",
        tenant_id="tenant-1",
        endpoint="/actions/evaluate",
        key="request-key-1",
        request_hash=request_hash,
        result_type="action",
        result_id=result_id,
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def make_event(event_id: str = "event-1") -> AuditEventRecord:
    return AuditEventRecord(
        event_id=event_id,
        stream_id="action-1",
        event_type="ACTION_PROPOSED",
        payload={"state": "PROPOSED"},
        occurred_at=NOW,
        event_hash=f"hash-{event_id}",
    )


def test_schema_migrates_and_enables_required_tables(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "aegisai.sqlite")
    tables = {
        row["name"]
        for row in database._connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"schema_migrations", "actions", "decisions", "approvals", "execution_attempts", "idempotency_records", "audit_events"} <= tables
    assert database._connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    database.close()


def test_evaluation_transaction_rolls_back_all_records_on_commit_failure(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "rollback.sqlite", before_commit=lambda: (_ for _ in ()).throw(RuntimeError("disk failure")))
    action = make_action(state=ActionState.PROPOSED)
    decision = make_decision(action)
    with pytest.raises(PersistenceError, match="rolled back"):
        with database.transaction() as repositories:
            repositories.persist_evaluation(
                action,
                decision,
                idempotency=make_idempotency(),
                audit_events=(make_event(),),
            )
    database.before_commit = None
    with database.transaction() as repositories:
        assert repositories.actions.get(action.action_id) is None
        assert repositories.decisions.get(decision.decision_id) is None
        assert repositories.idempotency.get_or_create(make_idempotency()) == make_idempotency()
        assert repositories.audit.list_stream(action.action_id) == []
    database.close()


def test_idempotency_same_request_reuses_record_and_conflicting_request_fails(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "idempotency.sqlite")
    with database.transaction() as repositories:
        assert repositories.idempotency.get_or_create(make_idempotency()) == make_idempotency()
    with database.transaction() as repositories:
        assert repositories.idempotency.get_or_create(make_idempotency()) == make_idempotency()
        with pytest.raises(IdempotencyConflictError):
            repositories.idempotency.get_or_create(make_idempotency(request_hash="different"))
    database.close()


def test_duplicate_evaluation_request_returns_existing_workflow_without_new_records(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "duplicate-evaluation.sqlite")
    action = make_action(state=ActionState.PROPOSED)
    decision = make_decision(action)
    request = make_idempotency()
    with database.transaction() as repositories:
        repositories.persist_evaluation(action, decision, idempotency=request)
    with database.transaction() as repositories:
        repositories.persist_evaluation(action, decision, idempotency=request)
        assert repositories.actions.get(action.action_id) is not None
    database.close()


def test_unique_action_fingerprint_conflict_is_durable_error(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "unique.sqlite")
    action = make_action(state=ActionState.PROPOSED)
    with database.transaction() as repositories:
        repositories.actions.insert(action)
    with database.transaction() as repositories:
        with pytest.raises(UniqueConstraintError):
            repositories.actions.insert(action.model_copy(update={"action_id": "action-2"}))
    database.close()


def test_compare_and_set_rejects_stale_state_and_persists_new_version(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "cas.sqlite")
    action = make_action(state=ActionState.PROPOSED)
    with database.transaction() as repositories:
        repositories.actions.insert(action)
    with database.transaction() as repositories:
        new_version = repositories.actions.compare_and_set_state(
            action.action_id,
            expected_state=ActionState.PROPOSED,
            expected_version=0,
            new_state=ActionState.EVALUATED,
        )
        assert new_version == 1
    with database.transaction() as repositories:
        persisted = repositories.actions.get(action.action_id)
        assert persisted is not None
        assert persisted.state == ActionState.EVALUATED
        assert persisted.row_version == 1
        with pytest.raises(StaleUpdateError):
            repositories.actions.compare_and_set_state(
                action.action_id,
                expected_state=ActionState.PROPOSED,
                expected_version=0,
                new_state=ActionState.AUTHORIZED,
            )
    database.close()


def test_execution_attempt_requires_valid_decision_and_approval(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "authorization.sqlite")
    denied_action = make_action()
    denied_decision = make_decision(denied_action, DecisionOutcome.DENY)
    execution = make_execution(denied_action, denied_decision)
    with database.transaction() as repositories:
        repositories.actions.insert(denied_action)
        repositories.decisions.insert(denied_decision)
        with pytest.raises(AuthorizationPersistenceError):
            repositories.persist_execution_attempt(execution, denied_action, denied_decision, now_utc=NOW)
    pending_canonical = make_action().canonical_action.model_copy(
        update={"resource": ResourceIdentity(kind="mock-record", canonical_id="record-2")}
    )
    pending_action = make_action().model_copy(
        update={
            "action_id": "action-2",
            "canonical_action": pending_canonical,
            "action_fingerprint": action_fingerprint(pending_canonical),
        }
    )
    pending_decision = make_decision(pending_action, DecisionOutcome.REQUIRE_APPROVAL).model_copy(
        update={"decision_id": "decision-2"}
    )
    pending_execution = make_execution(pending_action, pending_decision).model_copy(
        update={"execution_id": "execution-2", "execution_attempt_id": "attempt-2"}
    )
    with database.transaction() as repositories:
        repositories.actions.insert(pending_action)
        repositories.decisions.insert(pending_decision)
        with pytest.raises(AuthorizationPersistenceError):
            repositories.persist_execution_attempt(
                pending_execution,
                pending_action,
                pending_decision,
                make_approval(pending_action, ApprovalState.PENDING),
                now_utc=NOW,
            )
    database.close()


def test_execution_cannot_use_a_stale_approval_object_after_persisted_invalidation(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "stale-approval.sqlite")
    action = make_action()
    decision = make_decision(action, DecisionOutcome.REQUIRE_APPROVAL)
    approval = make_approval(action, ApprovalState.APPROVED)
    execution = make_execution(action, decision).model_copy(
        update={"approval_id": approval.approval_id}
    )
    with database.transaction() as repositories:
        repositories.actions.insert(action)
        repositories.decisions.insert(decision)
        repositories.approvals.insert(approval)
        repositories.approvals.compare_and_set_state(
            approval.approval_id,
            expected=ApprovalState.APPROVED,
            new=ApprovalState.INVALIDATED,
            expected_version=0,
        )
        with pytest.raises(AuthorizationPersistenceError, match="approval is required"):
            repositories.persist_execution_attempt(execution, action, decision, approval, now_utc=NOW)
    database.close()


def test_execution_persistence_rejects_expired_approval(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "expired-approval-at-boundary.sqlite")
    action = make_action()
    decision = make_decision(action, DecisionOutcome.REQUIRE_APPROVAL)
    approval = make_approval(action, ApprovalState.APPROVED).model_copy(
        update={"binding": make_approval(action, ApprovalState.APPROVED).binding.model_copy(update={"expires_at": NOW - timedelta(seconds=1)})}
    )
    execution = make_execution(action, decision).model_copy(update={"approval_id": approval.approval_id})
    with database.transaction() as repositories:
        repositories.actions.insert(action)
        repositories.decisions.insert(decision)
        repositories.approvals.insert(approval)
        with pytest.raises(AuthorizationPersistenceError, match="approval is expired"):
            repositories.persist_execution_attempt(execution, action, decision, approval, now_utc=NOW)
    database.close()


def test_execution_persistence_rejects_contradictory_authorization_binding(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "contradictory-execution-binding.sqlite")
    action = make_action()
    decision = make_decision(action).model_copy(update={"authorization_binding_hash": "different-binding"})
    execution = make_execution(action, decision)
    with database.transaction() as repositories:
        repositories.actions.insert(action)
        repositories.decisions.insert(decision)
        with pytest.raises(AuthorizationPersistenceError, match="authorization binding"):
            repositories.persist_execution_attempt(execution, action, decision, now_utc=NOW)
    database.close()


def test_execution_persistence_rejects_inconsistent_expiry_records(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "inconsistent-execution-expiry.sqlite")
    action = make_action()
    decision = make_decision(action).model_copy(update={"expires_at": NOW + timedelta(minutes=4)})
    execution = make_execution(action, decision)
    with database.transaction() as repositories:
        repositories.actions.insert(action)
        repositories.decisions.insert(decision)
        with pytest.raises(AuthorizationPersistenceError, match="expiry are inconsistent"):
            repositories.persist_execution_attempt(execution, action, decision, now_utc=NOW)
    database.close()


def _append_valid_audit_events(database: SQLiteDatabase) -> None:
    with database.transaction() as repositories:
        for event_id in ("audit-1", "audit-2"):
            payload = {"event_id": event_id, "state": "CHECKED"}
            repositories.audit.append(
                AuditEventRecord(
                    event_id=event_id,
                    stream_id="audit-stream",
                    event_type="SECURITY_CHECK",
                    payload=payload,
                    occurred_at=NOW,
                    event_hash=content_hash(payload),
                )
            )


def test_audit_chain_verifier_accepts_valid_chain(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "audit-valid.sqlite")
    _append_valid_audit_events(database)
    with database.transaction() as repositories:
        verification = repositories.audit.verify_chain()
        events = repositories.audit.list_stream("audit-stream")
    assert verification.valid
    assert verification.status == "VALID"
    assert verification.checked_events == 2
    assert all(event.event_hash.startswith("audit-event:v2:sha256:") for event in events)
    database.close()


def test_audit_chain_verifier_accepts_valid_multi_stream_chain(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "audit-multi-stream.sqlite")
    with database.transaction() as repositories:
        for event_id, stream_id in (("stream-1-event-1", "stream-1"), ("stream-2-event-1", "stream-2"), ("stream-1-event-2", "stream-1")):
            payload = {"event_id": event_id}
            repositories.audit.append(
                AuditEventRecord(
                    event_id=event_id,
                    stream_id=stream_id,
                    event_type="SECURITY_CHECK",
                    payload=payload,
                    occurred_at=NOW,
                    event_hash="ignored-before-persist",
                )
            )
        verification = repositories.audit.verify_chain()
    assert verification.valid
    assert verification.status == "VALID"
    assert verification.checked_events == 3
    database.close()


def test_empty_audit_chain_is_valid_but_contains_no_evidence(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "audit-empty.sqlite")
    with database.transaction() as repositories:
        verification = repositories.audit.verify_chain()
    assert verification.valid
    assert verification.status == "VALID"
    assert verification.checked_events == 0
    database.close()


def test_legacy_payload_only_audit_hash_is_not_reported_as_verified(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "audit-legacy.sqlite")
    payload = {"state": "LEGACY"}
    database._connection.execute(
        "INSERT INTO audit_events(event_id, stream_id, event_type, occurred_at, durable_sequence, event_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "legacy-1",
            "legacy-stream",
            "LEGACY_EVENT",
            NOW.isoformat(),
            1,
            content_hash(payload),
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
        ),
    )
    database._connection.commit()
    with database.transaction() as repositories:
        verification = repositories.audit.verify_chain()
    assert not verification.valid
    assert verification.status == "LEGACY_FORMAT_UNVERIFIED"
    database.close()


def test_legacy_event_followed_by_v2_event_is_not_fully_verified(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "audit-mixed.sqlite")
    payload = {"state": "LEGACY"}
    legacy_hash = content_hash(payload)
    database._connection.execute(
        "INSERT INTO audit_events(event_id, stream_id, event_type, occurred_at, durable_sequence, previous_event_hash, event_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "legacy-1",
            "mixed-stream",
            "LEGACY_EVENT",
            NOW.isoformat(),
            1,
            None,
            legacy_hash,
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
        ),
    )
    database._connection.commit()
    with database.transaction() as repositories:
        appended = repositories.audit.append(
            AuditEventRecord(
                event_id="v2-2",
                stream_id="mixed-stream",
                event_type="V2_EVENT",
                payload={"state": "V2"},
                occurred_at=NOW,
                event_hash="ignored-before-persist",
            )
        )
        verification = repositories.audit.verify_chain()
    assert appended.previous_event_hash == legacy_hash
    assert appended.event_hash.startswith("audit-event:v2:sha256:")
    assert not verification.valid
    assert verification.status == "LEGACY_FORMAT_UNVERIFIED"
    database.close()


@pytest.mark.parametrize(
    "field",
    (
        "event_id",
        "stream_id",
        "event_type",
        "actor_principal_id",
        "subject_principal_id",
        "occurred_at",
    ),
)
def test_audit_chain_verifier_detects_protected_metadata_tampering(
    tmp_path: Path, field: str
) -> None:
    database = SQLiteDatabase(tmp_path / f"audit-metadata-{field}.sqlite")
    _append_valid_audit_events(database)
    replacement = {
        "event_id": "tampered-event",
        "stream_id": "tampered-stream",
        "event_type": "TAMPERED_EVENT",
        "actor_principal_id": "tampered-actor",
        "subject_principal_id": "tampered-subject",
        "occurred_at": (NOW + timedelta(seconds=1)).isoformat(),
    }[field]
    database._connection.execute(
        f"UPDATE audit_events SET {field} = ? WHERE event_id = ?",
        (replacement, "audit-2"),
    )
    database._connection.commit()
    with database.transaction() as repositories:
        verification = repositories.audit.verify_chain()
    assert not verification.valid
    assert verification.status == "EVENT_HASH_MISMATCH"
    database.close()


@pytest.mark.parametrize(
    ("tamper_kind", "expected_status"),
    (
        ("event", "EVENT_HASH_MISMATCH"),
        ("link", "BROKEN_PREVIOUS_LINK"),
        ("sequence", "SEQUENCE_GAP"),
        ("malformed", "MALFORMED_DATA"),
        ("unknown-format", "UNSUPPORTED_FORMAT"),
        ("malformed-hash", "MALFORMED_HASH"),
    ),
)
def test_audit_chain_verifier_reports_each_supported_failure(
    tmp_path: Path, tamper_kind: str, expected_status: str
) -> None:
    database = SQLiteDatabase(tmp_path / f"audit-{tamper_kind}.sqlite")
    _append_valid_audit_events(database)
    if tamper_kind == "event":
        database._connection.execute(
            "UPDATE audit_events SET payload_json = ? WHERE event_id = ?",
            ('{"event_id":"audit-2","state":"TAMPERED"}', "audit-2"),
        )
    elif tamper_kind == "link":
        row = database._connection.execute(
            "SELECT * FROM audit_events WHERE event_id = ?", ("audit-2",)
        ).fetchone()
        replacement_hash = audit_event_hash(
            event_id=row["event_id"],
            stream_id=row["stream_id"],
            event_type=row["event_type"],
            actor_principal_id=row["actor_principal_id"],
            subject_principal_id=row["subject_principal_id"],
            occurred_at=datetime.fromisoformat(row["occurred_at"]),
            durable_sequence=row["durable_sequence"],
            previous_event_hash="audit-event:v2:sha256:wrong-link",
            payload=json.loads(row["payload_json"]),
        )
        database._connection.execute(
            "UPDATE audit_events SET previous_event_hash = ?, event_hash = ? WHERE event_id = ?",
            ("audit-event:v2:sha256:wrong-link", replacement_hash, "audit-2"),
        )
    elif tamper_kind == "sequence":
        row = database._connection.execute(
            "SELECT * FROM audit_events WHERE event_id = ?", ("audit-2",)
        ).fetchone()
        replacement_hash = audit_event_hash(
            event_id=row["event_id"],
            stream_id=row["stream_id"],
            event_type=row["event_type"],
            actor_principal_id=row["actor_principal_id"],
            subject_principal_id=row["subject_principal_id"],
            occurred_at=datetime.fromisoformat(row["occurred_at"]),
            durable_sequence=3,
            previous_event_hash=row["previous_event_hash"],
            payload=json.loads(row["payload_json"]),
        )
        database._connection.execute(
            "UPDATE audit_events SET durable_sequence = 3, event_hash = ? WHERE event_id = ?",
            (replacement_hash, "audit-2"),
        )
    elif tamper_kind == "unknown-format":
        database._connection.execute(
            "UPDATE audit_events SET event_hash = ? WHERE event_id = ?",
            ("unsupported:v9:whatever", "audit-2"),
        )
    elif tamper_kind == "malformed-hash":
        database._connection.execute(
            "UPDATE audit_events SET event_hash = ? WHERE event_id = ?",
            ("audit-event:v2:sha256:not-a-digest", "audit-2"),
        )
    else:
        database._connection.execute(
            "UPDATE audit_events SET payload_json = ? WHERE event_id = ?",
            ("{malformed", "audit-2"),
        )
    database._connection.commit()
    with database.transaction() as repositories:
        verification = repositories.audit.verify_chain()
    assert not verification.valid
    assert verification.status == expected_status
    database.close()


def test_execution_claim_and_outcome_preserve_unknown_state(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "execution-boundary.sqlite")
    action = make_action()
    decision = make_decision(action)
    execution = make_execution(action, decision)
    with database.transaction() as repositories:
        repositories.actions.insert(action)
        repositories.decisions.insert(decision)
        repositories.persist_execution_attempt(execution, action, decision, now_utc=NOW)
    with database.transaction() as repositories:
        assert repositories.actions.get(action.action_id).state == ActionState.EXECUTION_PENDING
        assert repositories.decisions.get(decision.decision_id).applicability == DecisionApplicability.CONSUMED
        repositories.executions.claim(execution.execution_attempt_id, expected_version=0)
    with database.transaction() as repositories:
        repositories.executions.record_outcome(
            execution.execution_attempt_id,
            expected_version=1,
            new=ExecutionState.OUTCOME_UNKNOWN,
        )
        assert repositories.actions.get(action.action_id).state == ActionState.OUTCOME_UNKNOWN
        with pytest.raises(PersistenceError, match="requires reconciliation"):
            repositories.executions.record_outcome(
                execution.execution_attempt_id,
                expected_version=2,
                new=ExecutionState.SUCCEEDED,
            )
    with database.transaction() as repositories:
        repositories.executions.record_outcome(
            execution.execution_attempt_id,
            expected_version=2,
            new=ExecutionState.SUCCEEDED,
            reconciled=True,
        )
        assert repositories.executions.get(execution.execution_attempt_id).state == ExecutionState.SUCCEEDED
        assert repositories.actions.get(action.action_id).state == ActionState.SUCCEEDED
    database.close()


def test_evaluation_workflow_persists_action_decision_approval_separately(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "workflow.sqlite")
    action = make_action(state=ActionState.PROPOSED)
    decision = make_decision(action, DecisionOutcome.REQUIRE_APPROVAL)
    approval = make_approval(action, ApprovalState.PENDING)
    with database.transaction() as repositories:
        repositories.persist_evaluation(action, decision, approval, audit_events=(make_event(),))
    with database.transaction() as repositories:
        assert repositories.actions.get(action.action_id).state == ActionState.PROPOSED
        assert repositories.decisions.get(decision.decision_id).outcome == DecisionOutcome.REQUIRE_APPROVAL
        assert repositories.approvals.get(approval.approval_id).state == ApprovalState.PENDING
        assert repositories.audit.list_stream(action.action_id)[0].event_type == "ACTION_PROPOSED"
    database.close()


def test_shared_database_serializes_concurrent_same_key_idempotency(tmp_path: Path) -> None:
    path = tmp_path / "shared.sqlite"
    barrier = threading.Barrier(2)

    def worker() -> str:
        database = SQLiteDatabase(path)
        barrier.wait()
        try:
            with database.transaction() as repositories:
                result = repositories.idempotency.get_or_create(make_idempotency())
                return result.result_id
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: worker(), range(2)))
    assert results == ["action-1", "action-1"]


def test_shared_database_compare_and_set_allows_one_winner(tmp_path: Path) -> None:
    path = tmp_path / "shared-cas.sqlite"
    seed = SQLiteDatabase(path)
    action = make_action(state=ActionState.PROPOSED)
    with seed.transaction() as repositories:
        repositories.actions.insert(action)
    seed.close()
    barrier = threading.Barrier(2)

    def worker() -> str:
        database = SQLiteDatabase(path)
        barrier.wait()
        try:
            with database.transaction() as repositories:
                try:
                    repositories.actions.compare_and_set_state(
                        action.action_id,
                        expected_state=ActionState.PROPOSED,
                        expected_version=0,
                        new_state=ActionState.EVALUATED,
                    )
                    return "won"
                except StaleUpdateError:
                    return "lost"
        finally:
            database.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: worker(), range(2)))
    assert sorted(results) == ["lost", "won"]


def test_task_compare_and_set_preserves_terminal_lifecycle(tmp_path: Path) -> None:
    from aegisai.domain.entities import TaskRecord

    database = SQLiteDatabase(tmp_path / "task-cas.sqlite")
    task = TaskRecord(
        task_id="task-1",
        subject_principal_id="subject-1",
        session_id="session-1",
        agent_registration_version_id="agent-v1",
        original_request="request",
        objective="objective",
        tenant_id="tenant-1",
        environment="sandbox",
        created_at=NOW,
    )
    with database.transaction() as repositories:
        repositories.tasks.insert(task)
        assert repositories.tasks.compare_and_set_state(
            task.task_id,
            expected_state=TaskState.ACTIVE,
            expected_version=0,
            new_state=TaskState.COMPLETED,
        ) == 1
    with database.transaction() as repositories:
        persisted = repositories.tasks.get(task.task_id)
        assert persisted is not None
        assert persisted.state == TaskState.COMPLETED
        with pytest.raises(StaleUpdateError):
            repositories.tasks.compare_and_set_state(
                task.task_id,
                expected_state=TaskState.ACTIVE,
                expected_version=0,
                new_state=TaskState.CANCELLED,
            )
    database.close()
