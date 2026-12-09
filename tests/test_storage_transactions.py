"""F10 regression tests: transaction isolation on a shared SQLiteDatabase.

Interleavings are forced deterministically: a competing transaction is attempted on
another thread from inside the holder's transaction (or its commit hook) and joined
before the holder continues. A short ``busy_timeout_ms`` bounds the competitor's wait
for the per-instance lock. No sleeps are used.

The workflow seed below is local to this module on purpose, so these tests do not
depend on helpers inside other test modules.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from aegisai.application.authentication import (
    AuthenticationUnavailable,
    DevelopmentApiKeyResolver,
)
from aegisai.application.contracts import EvaluationRequest
from aegisai.application.evaluation import EvaluationService
from aegisai.application.provisioning import DevelopmentCredentialIssuer
from aegisai.domain.entities import TaskRecord
from aegisai.domain.enums import (
    CredentialType,
    DecisionOutcome,
    PrincipalType,
    RegistrationStatus,
    SideEffectClass,
)
from aegisai.domain.fingerprints import content_hash
from aegisai.domain.policies import PolicyDocument, PolicyRule, PolicyScope, PolicyVersion
from aegisai.domain.registrations import AgentRegistrationVersion, ToolOperationRegistrationVersion
from aegisai.domain.value_objects import (
    OperationSecurityProfile,
    ResourceIdentity,
    ResourcePrecondition,
)
from aegisai.enforcement.document_store import MockDocumentStore
from aegisai.enforcement.gateway import ExecutionGateway, ExecutionRequest
from aegisai.identity.models import Credential, Principal
from aegisai.storage.errors import NestedTransactionError, PersistenceError
from aegisai.storage.models import AuditEventRecord
from aegisai.storage.sqlite import SQLiteDatabase

SANDBOX = frozenset({"sandbox"})
SHORT_WAIT_MS = 100
NOW = datetime(2026, 10, 26, 12, 0, tzinfo=timezone.utc)


def principal(principal_id: str) -> Principal:
    return Principal(
        principal_id=principal_id,
        principal_type=PrincipalType.AGENT,
        tenant_id="tenant-1",
        environment="sandbox",
    )


def stored_principals(database: SQLiteDatabase) -> list[str]:
    with database.transaction() as repositories:
        rows = repositories.connection.execute("SELECT principal_id FROM principals").fetchall()
    return sorted(row["principal_id"] for row in rows)


def count(database: SQLiteDatabase, table: str) -> int:
    with database.transaction() as repositories:
        return repositories.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def on_other_thread(function: Callable[[], Any]) -> Any:
    """Run ``function`` to completion on another thread; return its result or exception."""
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["value"] = function()
        except BaseException as error:  # noqa: BLE001 - reported to the caller
            outcome["value"] = error

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    return outcome["value"]


def competing_insert(database: SQLiteDatabase, principal_id: str) -> Callable[[], str]:
    def attempt() -> str:
        with database.transaction() as repositories:
            repositories.principals.insert(principal(principal_id))
        return "committed"

    return attempt


@pytest.fixture
def database(tmp_path: Path) -> Iterator[SQLiteDatabase]:
    database = SQLiteDatabase(tmp_path / "transactions.sqlite", busy_timeout_ms=SHORT_WAIT_MS)
    yield database
    database.close()


# --- Isolation between threads ---------------------------------------------------------


def test_competing_transaction_waits_and_cannot_destroy_holder(database: SQLiteDatabase) -> None:
    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        competitor = on_other_thread(competing_insert(database, "b1"))
        assert database._connection.in_transaction
        repositories.principals.insert(principal("a2"))
        repositories.principals.insert(principal("a3"))
    assert isinstance(competitor, PersistenceError)
    assert str(competitor) == "database busy"
    assert stored_principals(database) == ["a1", "a2", "a3"]


def test_holder_commit_contains_only_its_own_work(database: SQLiteDatabase) -> None:
    def failing_hook() -> None:
        raise RuntimeError("competitor fails at commit")

    def competitor() -> str:
        with database.transaction(before_commit=failing_hook) as repositories:
            repositories.principals.insert(principal("c1"))
        return "committed"

    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        first = on_other_thread(competing_insert(database, "b1"))
        second = on_other_thread(competitor)
        repositories.principals.insert(principal("a2"))
    assert str(first) == str(second) == "database busy"
    assert stored_principals(database) == ["a1", "a2"]


def test_waiting_transaction_proceeds_after_holder_commits(tmp_path: Path) -> None:
    # Documents the new waiting behaviour. Under the old code its outcome depended on
    # thread timing, so it is not counted as an F10 detector.
    database = SQLiteDatabase(tmp_path / "waiting.sqlite", busy_timeout_ms=5_000)
    entered = threading.Event()
    seen: dict[str, list[str]] = {}

    def waiter() -> None:
        entered.set()
        try:
            with database.transaction() as repositories:
                rows = repositories.connection.execute("SELECT principal_id FROM principals")
                seen["rows"] = sorted(row["principal_id"] for row in rows)
                repositories.principals.insert(principal("b1"))
        except Exception as error:  # noqa: BLE001 - asserted below
            seen["error"] = [repr(error)]

    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        thread = threading.Thread(target=waiter)
        thread.start()
        entered.wait()
        repositories.principals.insert(principal("a2"))
    thread.join()
    # The holder kept the lock until commit, so the waiter saw exactly its committed work.
    assert "error" not in seen
    assert seen["rows"] == ["a1", "a2"]
    assert stored_principals(database) == ["a1", "a2", "b1"]
    database.close()


# --- Nested transactions ---------------------------------------------------------------


def test_nested_transaction_is_rejected_and_outer_survives(database: SQLiteDatabase) -> None:
    with database.transaction() as repositories:
        repositories.principals.insert(principal("o1"))
        with pytest.raises(NestedTransactionError):
            with database.transaction():
                pass
        assert database._connection.in_transaction
        repositories.principals.insert(principal("o2"))
    assert stored_principals(database) == ["o1", "o2"]


def test_nested_rejection_then_outer_failure_rolls_back_everything(
    database: SQLiteDatabase,
) -> None:
    observed: dict[str, object] = {}
    with pytest.raises(PersistenceError, match="rolled back") as outer:
        with database.transaction() as repositories:
            repositories.principals.insert(principal("o1"))
            try:
                with database.transaction():
                    pass
            except PersistenceError as error:
                observed["nested"] = error
            observed["outer_active"] = database._connection.in_transaction
            raise RuntimeError("outer fails")
    # The original code raised a plain PersistenceError here after rolling back the
    # outer transaction, so these two assertions are the F10 detectors.
    assert isinstance(observed["nested"], NestedTransactionError)
    assert observed["outer_active"] is True
    assert isinstance(outer.value.__cause__, RuntimeError)
    assert stored_principals(database) == []


def test_nested_resolver_call_fails_closed_without_destroying_outer(
    database: SQLiteDatabase,
) -> None:
    resolver = DevelopmentApiKeyResolver(database, allowed_environments=SANDBOX)
    with database.transaction() as repositories:
        repositories.principals.insert(principal("o1"))
        with pytest.raises(AuthenticationUnavailable):
            resolver.resolve("Bearer aegis_dev_key-1." + "A" * 43)
        repositories.principals.insert(principal("o2"))
    assert stored_principals(database) == ["o1", "o2"]


def test_close_inside_own_transaction_is_rejected(database: SQLiteDatabase) -> None:
    with database.transaction() as repositories:
        repositories.principals.insert(principal("o1"))
        with pytest.raises(NestedTransactionError):
            database.close()
        repositories.principals.insert(principal("o2"))
    assert stored_principals(database) == ["o1", "o2"]


def test_close_waits_for_other_threads_transaction(database: SQLiteDatabase) -> None:
    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        closer = on_other_thread(database.close)
        repositories.principals.insert(principal("a2"))
    assert str(closer) == "database busy"
    assert stored_principals(database) == ["a1", "a2"]


def nested_transaction(database: SQLiteDatabase) -> None:
    with database.transaction():
        pass


@pytest.mark.parametrize(
    "nested_operation",
    [nested_transaction, SQLiteDatabase.close],
    ids=["nested-transaction", "nested-close"],
)
def test_nested_rejection_keeps_outer_lock_against_competing_thread(
    database: SQLiteDatabase, nested_operation: Callable[[SQLiteDatabase], None]
) -> None:
    rejected = threading.Event()
    competitor_done = threading.Event()
    competitor: dict[str, object] = {}

    def compete() -> None:
        rejected.wait()
        try:
            competing_insert(database, "b1")()
            competitor["outcome"] = "committed"
        except PersistenceError as error:
            competitor["outcome"] = error
        competitor_done.set()

    thread = threading.Thread(target=compete)
    thread.start()
    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        with pytest.raises(NestedTransactionError):
            nested_operation(database)
        rejected.set()
        competitor_done.wait()
        # The competitor ran to completion while the outer transaction was still open.
        assert database._connection.in_transaction
        assert database._transaction_lock._is_owned()
        repositories.principals.insert(principal("a2"))
    thread.join()
    assert str(competitor["outcome"]) == "database busy"
    assert stored_principals(database) == ["a1", "a2"]
    assert not database._transaction_lock._is_owned()


# --- Cross-thread context exit -----------------------------------------------------------


@pytest.mark.parametrize("exit_with", ["no-exception", "exception"])
def test_transaction_context_exited_on_another_thread_is_reported(
    tmp_path: Path, exit_with: str
) -> None:
    database = SQLiteDatabase(tmp_path / "cross-thread.sqlite", busy_timeout_ms=SHORT_WAIT_MS)
    entered = threading.Event()
    exited = threading.Event()
    contexts: list[Any] = []

    def enter_and_hand_over() -> None:
        context = database.transaction()
        repositories = context.__enter__()
        repositories.principals.insert(principal("x1"))
        contexts.append(context)
        entered.set()
        exited.wait()

    owner = threading.Thread(target=enter_and_hand_over)
    owner.start()
    entered.wait()
    context = contexts[0]
    original = RuntimeError("caller failed")
    try:
        with pytest.raises(PersistenceError, match="exited on a thread that did not enter it"):
            if exit_with == "exception":
                context.__exit__(RuntimeError, original, None)
            else:
                context.__exit__(None, None, None)
        # The work was rolled back, never committed, and the lock was not released.
        assert not database._connection.in_transaction
        assert database._transaction_lock.acquire(blocking=False) is False
        assert str(on_other_thread(competing_insert(database, "b1"))) == "database busy"
        rows = database._connection.execute("SELECT COUNT(*) FROM principals").fetchone()[0]
        assert rows == 0
    finally:
        exited.set()
        owner.join()
        # The instance is unusable by design; release the file handle directly.
        database._connection.close()


# --- Begin, commit and rollback ownership ----------------------------------------------


def test_failed_begin_reports_could_not_begin_and_releases_lock(
    database: SQLiteDatabase, tmp_path: Path
) -> None:
    holder = sqlite3.connect(tmp_path / "transactions.sqlite", isolation_level=None)
    holder.execute("PRAGMA busy_timeout = 0")
    holder.execute("BEGIN IMMEDIATE")
    holder.execute(
        "INSERT INTO principals(principal_id, payload_json) VALUES (?, ?)",
        ("h1", principal("h1").model_dump_json(exclude={"row_version"})),
    )
    with pytest.raises(PersistenceError, match="could not begin"):
        with database.transaction():
            pass
    assert holder.in_transaction
    holder.execute("COMMIT")
    holder.close()
    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
    assert stored_principals(database) == ["a1", "h1"]


def test_transaction_ended_before_commit_is_reported(database: SQLiteDatabase) -> None:
    with pytest.raises(PersistenceError, match="ended before commit"):
        with database.transaction() as repositories:
            repositories.principals.insert(principal("a1"))
            repositories.connection.execute("ROLLBACK")
    assert stored_principals(database) == []


@pytest.mark.parametrize("level", ["database", "call"])
def test_commit_hook_failure_rolls_back_everything(database: SQLiteDatabase, level: str) -> None:
    def failing_hook() -> None:
        raise RuntimeError("hook failed")

    if level == "database":
        database.before_commit = failing_hook
    with pytest.raises(PersistenceError, match="rolled back"):
        with database.transaction(
            before_commit=failing_hook if level == "call" else None
        ) as repositories:
            repositories.principals.insert(principal("a1"))
            repositories.principals.insert(principal("a2"))
    database.before_commit = None
    assert stored_principals(database) == []


def test_interrupt_rolls_back_releases_lock_and_is_reraised(database: SQLiteDatabase) -> None:
    def interrupt() -> None:
        raise KeyboardInterrupt

    database.before_commit = interrupt
    with pytest.raises(KeyboardInterrupt):
        with database.transaction() as repositories:
            repositories.principals.insert(principal("a1"))
    database.before_commit = None
    assert not database._connection.in_transaction
    assert on_other_thread(competing_insert(database, "b1")) == "committed"
    assert stored_principals(database) == ["b1"]


class InterruptAfterAcquire:
    """Lock stand-in that acquires the real lock, then raises as if interrupted."""

    def __init__(self, lock: Any) -> None:
        self.lock = lock

    def acquire(self, *args: Any, **kwargs: Any) -> bool:
        assert self.lock.acquire(*args, **kwargs)
        raise KeyboardInterrupt

    def release(self) -> None:
        self.lock.release()

    def _is_owned(self) -> bool:
        return self.lock._is_owned()


@pytest.mark.parametrize("operation", ["transaction", "close"])
def test_interrupt_immediately_after_lock_acquisition_releases_lock(
    tmp_path: Path, operation: str
) -> None:
    database = SQLiteDatabase(tmp_path / "interrupt.sqlite", busy_timeout_ms=SHORT_WAIT_MS)
    real_lock = database._transaction_lock
    database._transaction_lock = InterruptAfterAcquire(real_lock)
    with pytest.raises(KeyboardInterrupt):
        if operation == "transaction":
            with database.transaction():
                pass
        else:
            database.close()
    database._transaction_lock = real_lock
    assert not real_lock._is_owned()
    assert not database._connection.in_transaction
    assert on_other_thread(competing_insert(database, "b1")) == "committed"
    database.close()


@pytest.mark.parametrize("timeout", [-1, -5_000])
def test_negative_busy_timeout_is_rejected_at_construction(tmp_path: Path, timeout: int) -> None:
    with pytest.raises(ValueError, match="busy_timeout_ms"):
        SQLiteDatabase(tmp_path / "negative.sqlite", busy_timeout_ms=timeout)
    assert not (tmp_path / "negative.sqlite").exists()


def test_zero_busy_timeout_is_accepted(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "zero.sqlite", busy_timeout_ms=0)
    with database.transaction() as repositories:
        repositories.principals.insert(principal("a1"))
        assert str(on_other_thread(competing_insert(database, "b1"))) == "database busy"
    assert stored_principals(database) == ["a1"]
    database.close()


# --- Local workflow seed ----------------------------------------------------------------


class FixedClock:
    def now_utc(self) -> datetime:
        return NOW

    def monotonic(self) -> float:
        return NOW.timestamp()


def document_identity() -> ResourceIdentity:
    return ResourceIdentity(
        kind="mock_document",
        canonical_id=(
            '{"collection":"reports","document":"doc-1",'
            '"environment":"sandbox","tenant":"tenant-1"}'
        ),
    )


def evaluation_request() -> EvaluationRequest:
    return EvaluationRequest(
        request_id="request-1",
        credential_id="credential-1",
        idempotency_key="evaluation-1",
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="document-tool-v1",
        operation="update_document",
        resource=document_identity(),
        arguments={"content": {"state": "UPDATED"}},
        resource_preconditions=(ResourcePrecondition(kind="VERSION", expected_value="1"),),
    )


def seed_workflow(path: Path) -> SQLiteDatabase:
    """Seed one ALLOW path for a document update; the lock timeout is short from the start."""
    database = SQLiteDatabase(path, busy_timeout_ms=SHORT_WAIT_MS)
    human = Principal(
        principal_id="principal-1",
        principal_type=PrincipalType.HUMAN,
        tenant_id="tenant-1",
        environment="sandbox",
        scopes=frozenset({"document:update"}),
    )
    credential = Credential(
        credential_id="credential-1",
        principal_id=human.principal_id,
        credential_type=CredentialType.HUMAN_INTERACTIVE,
        credential_hash="test-hash",
        scopes=frozenset({"document:update"}),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )
    task = TaskRecord(
        task_id="task-1",
        subject_principal_id=human.principal_id,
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
    tool = ToolOperationRegistrationVersion(
        tool_id="document-store",
        operation="update_document",
        version_id="document-tool-v1",
        adapter_id="mock-document-store",
        adapter_capability_version="v1",
        operation_security_profile=OperationSecurityProfile(
            profile_id="document-update-profile",
            requires_human_approval=False,
            side_effect_class=SideEffectClass.CONDITIONALLY_IDEMPOTENT_WRITE,
            supports_conditional_execution=True,
            required_scopes=frozenset({"document:update"}),
        ),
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
        repositories.principals.insert(human)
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
    return database


def audit_event_types(database: SQLiteDatabase) -> list[str]:
    with database.transaction() as repositories:
        assert repositories.audit.verify_chain().valid
        rows = repositories.connection.execute(
            "SELECT event_type FROM audit_events ORDER BY durable_sequence"
        ).fetchall()
    return [row["event_type"] for row in rows]


# --- Services under a competing transaction --------------------------------------------


def compete_on_every_commit(database: SQLiteDatabase) -> list[object]:
    """Install a commit hook that attempts a transaction on another thread."""
    outcomes: list[object] = []

    def hook() -> None:
        outcomes.append(on_other_thread(lambda: competing_insert(database, "intruder")()))

    database.before_commit = hook
    return outcomes


def test_credential_issuance_token_always_has_a_stored_credential(tmp_path: Path) -> None:
    database = SQLiteDatabase(tmp_path / "issue.sqlite", busy_timeout_ms=SHORT_WAIT_MS)
    with database.transaction() as repositories:
        repositories.principals.insert(principal("agent-1"))
    resolver = DevelopmentApiKeyResolver(database, allowed_environments=SANDBOX)
    outcomes: list[object] = []

    def hook() -> None:
        outcomes.append(
            on_other_thread(lambda: resolver.resolve("Bearer aegis_dev_key-1." + "A" * 43))
        )

    database.before_commit = hook
    issued = DevelopmentCredentialIssuer(database, allowed_environments=SANDBOX).issue(
        "agent-1", scopes=frozenset({"evaluate:records"}), ttl=timedelta(hours=1)
    )
    database.before_commit = None
    assert len(outcomes) == 1 and isinstance(outcomes[0], AuthenticationUnavailable)
    assert resolver.resolve(f"Bearer {issued.token}").credential_id == issued.credential_id
    assert count(database, "credentials") == 1
    database.close()


def run_evaluation(
    tmp_path: Path, name: str, *, compete: bool
) -> tuple[Any, list[str], list[object]]:
    database = seed_workflow(tmp_path / f"{name}.sqlite")
    outcomes = compete_on_every_commit(database) if compete else []
    result = EvaluationService(database, clock=FixedClock()).evaluate(evaluation_request())
    database.before_commit = None
    assert result.outcome == DecisionOutcome.ALLOW
    assert count(database, "actions") == 1
    assert count(database, "decisions") == 1
    with database.transaction() as repositories:
        assert repositories.actions.get(result.action.action_id) is not None
    events = audit_event_types(database)
    assert "intruder" not in stored_principals(database)
    database.close()
    return result, events, outcomes


def test_evaluation_allow_implies_persisted_workflow(tmp_path: Path) -> None:
    _, baseline_events, _ = run_evaluation(tmp_path, "baseline", compete=False)
    _, raced_events, outcomes = run_evaluation(tmp_path, "raced", compete=True)
    assert outcomes and all(str(outcome) == "database busy" for outcome in outcomes)
    assert baseline_events
    assert raced_events == baseline_events


def run_gateway(
    tmp_path: Path, name: str, *, compete: bool
) -> tuple[object, list[str], list[object]]:
    database = seed_workflow(tmp_path / f"{name}.sqlite")
    resource = MockDocumentStore(tmp_path / f"{name}-resource.sqlite", clock=FixedClock())
    resource.seed_document(document_identity(), {"state": "ORIGINAL"})
    evaluated = EvaluationService(database, clock=FixedClock()).evaluate(evaluation_request())
    assert evaluated.action is not None and evaluated.decision is not None
    outcomes = compete_on_every_commit(database) if compete else []
    gateway = ExecutionGateway(database, resource, worker_id="worker-1", clock=FixedClock())
    result = gateway.execute(
        ExecutionRequest(
            action_id=evaluated.action.action_id,
            decision_id=evaluated.decision.decision_id,
            expected_fingerprint=evaluated.action.action_fingerprint,
            execution_idempotency_key="execution-key",
        ),
        credential_id="credential-1",
    )
    database.before_commit = None
    with database.transaction() as repositories:
        attempt = repositories.executions.get(result.execution_attempt_id)
        assert attempt is not None and attempt.state == result.state
    events = audit_event_types(database)
    assert "intruder" not in stored_principals(database)
    database.close()
    resource.close()
    return result, events, outcomes


def test_gateway_persistence_is_unchanged_by_competing_transactions(tmp_path: Path) -> None:
    baseline, baseline_events, _ = run_gateway(tmp_path, "baseline", compete=False)
    raced, raced_events, outcomes = run_gateway(tmp_path, "raced", compete=True)
    assert outcomes and all(str(outcome) == "database busy" for outcome in outcomes)
    assert raced.state == baseline.state
    assert raced.state.value == "SUCCEEDED"
    assert raced.operation_occurred is True
    assert raced_events == baseline_events


def test_audit_events_are_never_silently_lost(database: SQLiteDatabase) -> None:
    def event(event_id: str) -> AuditEventRecord:
        return AuditEventRecord.now(
            event_id=event_id, stream_id="stream-1", event_type="TEST", event_hash=f"h-{event_id}"
        )

    with database.transaction() as repositories:
        repositories.audit.append(event("e1"))
        competitor = on_other_thread(competing_insert(database, "b1"))
        repositories.audit.append(event("e2"))
    assert str(competitor) == "database busy"
    with database.transaction() as repositories:
        assert [item.event_id for item in repositories.audit.list_stream("stream-1")] == [
            "e1",
            "e2",
        ]
        assert repositories.audit.verify_chain().valid
