from __future__ import annotations

import json
import sqlite3
import threading
from threading import RLock
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

from aegisai.domain.entities import (
    ActionProposal,
    ApprovalRecord,
    DecisionRecord,
    ExecutionAttemptRecord,
    TaskRecord,
)
from aegisai.domain.fingerprints import (
    AUDIT_EVENT_HASH_FORMAT_PREFIX,
    audit_event_hash,
    content_hash,
)
from aegisai.domain.enums import (
    ActionState,
    ApprovalState,
    DecisionApplicability,
    ExecutionState,
    ReconciliationState,
    TaskState,
)
from aegisai.domain.registrations import (
    AgentRegistrationVersion,
    ToolOperationRegistrationVersion,
)
from aegisai.domain.policies import ApprovalAuthorityPolicy, PolicyActivation, PolicyVersion
from aegisai.identity.models import Credential, DelegationGrant, Principal

from .errors import (
    AuthorizationPersistenceError,
    ActionFingerprintCollisionError,
    IdempotencyConflictError,
    InvalidPersistedRecordError,
    MigrationError,
    NestedTransactionError,
    PersistenceError,
    StaleUpdateError,
    UniqueConstraintError,
)
from .models import AuditEventRecord, AuditVerificationResult, IdempotencyRecord, ScopedIdempotencyRecord


SCHEMA_VERSION = 4
_DATABASE_INIT_LOCK = RLock()


def _json_default(value: Any) -> str:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def _dump(value: Any) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json", exclude_none=False)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)


def _load(model: type[Any], payload: str) -> Any:
    try:
        return model.model_validate_json(payload)
    except (ValidationError, ValueError) as error:
        raise InvalidPersistedRecordError("persisted record failed validation") from error


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _has_sha256_digest(value: str, prefix: str) -> bool:
    digest = value.removeprefix(prefix)
    return (
        value.startswith(prefix)
        and len(digest) == 64
        and all(character in "0123456789abcdef" for character in digest)
    )


MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        applied_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS principals (
        principal_id TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS credentials (
        credential_id TEXT PRIMARY KEY,
        principal_id TEXT NOT NULL REFERENCES principals(principal_id),
        status TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS delegations (
        grant_id TEXT PRIMARY KEY,
        subject_principal_id TEXT NOT NULL REFERENCES principals(principal_id),
        acting_principal_id TEXT NOT NULL REFERENCES principals(principal_id),
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY,
        subject_principal_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        environment TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS agent_registration_versions (
        version_id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL,
        status TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS tool_operation_registration_versions (
        version_id TEXT PRIMARY KEY,
        tool_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        status TEXT NOT NULL,
        adapter_capability_version TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS actions (
        action_id TEXT PRIMARY KEY,
        action_fingerprint TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL,
        row_version INTEGER NOT NULL DEFAULT 0,
        expires_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS decisions (
        decision_id TEXT PRIMARY KEY,
        action_id TEXT NOT NULL REFERENCES actions(action_id),
        action_fingerprint TEXT NOT NULL,
        applicability TEXT NOT NULL,
        row_version INTEGER NOT NULL DEFAULT 0,
        expires_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS approvals (
        approval_id TEXT PRIMARY KEY,
        action_id TEXT NOT NULL REFERENCES actions(action_id),
        action_fingerprint TEXT NOT NULL,
        state TEXT NOT NULL,
        row_version INTEGER NOT NULL DEFAULT 0,
        expires_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS execution_attempts (
        execution_attempt_id TEXT PRIMARY KEY,
        execution_id TEXT NOT NULL UNIQUE,
        action_id TEXT NOT NULL REFERENCES actions(action_id),
        decision_id TEXT NOT NULL REFERENCES decisions(decision_id),
        principal_id TEXT NOT NULL,
        execution_idempotency_key TEXT NOT NULL,
        action_fingerprint TEXT NOT NULL,
        state TEXT NOT NULL,
        row_version INTEGER NOT NULL DEFAULT 0,
        payload_json TEXT NOT NULL,
        UNIQUE (principal_id, execution_idempotency_key)
    );

    CREATE TABLE IF NOT EXISTS idempotency_records (
        principal_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        idempotency_key TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        result_type TEXT NOT NULL,
        result_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT,
        PRIMARY KEY (principal_id, tenant_id, endpoint, idempotency_key)
    );

    CREATE TABLE IF NOT EXISTS audit_events (
        event_id TEXT PRIMARY KEY,
        stream_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        actor_principal_id TEXT,
        subject_principal_id TEXT,
        occurred_at TEXT NOT NULL,
        durable_sequence INTEGER NOT NULL UNIQUE,
        previous_event_hash TEXT,
        event_hash TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_decisions_action ON decisions(action_id);
    CREATE INDEX IF NOT EXISTS idx_approvals_action ON approvals(action_id);
    CREATE INDEX IF NOT EXISTS idx_execution_action ON execution_attempts(action_id);
    CREATE INDEX IF NOT EXISTS idx_audit_stream_sequence ON audit_events(stream_id, durable_sequence);
    """,
    2: """
    ALTER TABLE idempotency_records RENAME TO idempotency_records_legacy;

    CREATE TABLE idempotency_records (
        acting_principal_id TEXT NOT NULL,
        subject_principal_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        environment TEXT NOT NULL,
        task_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        idempotency_key TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        result_type TEXT NOT NULL,
        result_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT,
        scope_version INTEGER NOT NULL DEFAULT 2 CHECK (scope_version >= 2),
        PRIMARY KEY (
            acting_principal_id,
            subject_principal_id,
            tenant_id,
            environment,
            task_id,
            operation,
            endpoint,
            idempotency_key
        )
    );

    CREATE TABLE migration_2_idempotency_guard (
        guard_id INTEGER PRIMARY KEY CHECK (guard_id = 1),
        legacy_row_count INTEGER NOT NULL
    );

    INSERT INTO migration_2_idempotency_guard(guard_id, legacy_row_count)
    SELECT 1, COUNT(*) FROM idempotency_records_legacy;

    CREATE TABLE policy_versions (
        policy_version_id TEXT PRIMARY KEY,
        policy_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        environment TEXT NOT NULL,
        content_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        created_by TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE TABLE policy_activations (
        activation_id TEXT PRIMARY KEY,
        policy_version_id TEXT NOT NULL REFERENCES policy_versions(policy_version_id),
        tenant_id TEXT NOT NULL,
        environment TEXT NOT NULL,
        activation_sequence INTEGER NOT NULL,
        activated_at TEXT NOT NULL,
        activated_by TEXT NOT NULL,
        predecessor_version_id TEXT,
        payload_json TEXT NOT NULL,
        UNIQUE (tenant_id, environment, activation_sequence)
    );

    CREATE INDEX idx_policy_activations_scope
        ON policy_activations(tenant_id, environment, activation_sequence);
    """,
    3: """
    ALTER TABLE principals ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE credentials ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE delegations ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE tasks ADD COLUMN state TEXT NOT NULL DEFAULT 'ACTIVE';
    ALTER TABLE tasks ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE agent_registration_versions ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE tool_operation_registration_versions ADD COLUMN row_version INTEGER NOT NULL DEFAULT 0;

    CREATE TABLE approval_authority_policy_versions (
        authority_policy_version_id TEXT PRIMARY KEY,
        authority_policy_id TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        environment TEXT NOT NULL,
        tool_id TEXT NOT NULL,
        operation TEXT NOT NULL,
        resource_kind TEXT,
        resource_id TEXT,
        applicable_policy_activation_id TEXT,
        effective_from TEXT,
        effective_until TEXT,
        content_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    );

    CREATE INDEX idx_approval_authority_scope
        ON approval_authority_policy_versions(tenant_id, environment, tool_id, operation);
    """,
    4: """
    ALTER TABLE actions ADD COLUMN acting_principal_id TEXT;
    ALTER TABLE actions ADD COLUMN credential_id TEXT;
    ALTER TABLE actions ADD COLUMN delegation_grant_id TEXT;

    ALTER TABLE execution_attempts ADD COLUMN approval_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN subject_principal_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN acting_principal_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN execution_worker_principal_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN tenant_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN environment TEXT;
    ALTER TABLE execution_attempts ADD COLUMN adapter_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN adapter_capability_version TEXT;
    ALTER TABLE execution_attempts ADD COLUMN policy_snapshot_hash TEXT;
    ALTER TABLE execution_attempts ADD COLUMN registration_snapshot_hash TEXT;
    ALTER TABLE execution_attempts ADD COLUMN resource_precondition_fingerprint TEXT;
    ALTER TABLE execution_attempts ADD COLUMN worker_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN claim_token TEXT;
    ALTER TABLE execution_attempts ADD COLUMN fencing_epoch INTEGER;
    ALTER TABLE execution_attempts ADD COLUMN claim_state TEXT NOT NULL DEFAULT 'HISTORICAL_UNVERIFIED';
    ALTER TABLE execution_attempts ADD COLUMN claimed_at TEXT;
    ALTER TABLE execution_attempts ADD COLUMN lease_expires_at TEXT;
    ALTER TABLE execution_attempts ADD COLUMN last_heartbeat_at TEXT;
    ALTER TABLE execution_attempts ADD COLUMN attempt_number INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE execution_attempts ADD COLUMN retry_authorization_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN invocation_token TEXT;
    ALTER TABLE execution_attempts ADD COLUMN started_at TEXT;
    ALTER TABLE execution_attempts ADD COLUMN completed_at TEXT;
    ALTER TABLE execution_attempts ADD COLUMN external_operation_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN operation_occurred INTEGER;
    ALTER TABLE execution_attempts ADD COLUMN result_reference TEXT;
    ALTER TABLE execution_attempts ADD COLUMN error_reference TEXT;
    ALTER TABLE execution_attempts ADD COLUMN reconciliation_state TEXT;
    ALTER TABLE execution_attempts ADD COLUMN audit_stream_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN claim_event_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN start_event_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN outcome_event_id TEXT;
    ALTER TABLE execution_attempts ADD COLUMN authorization_binding_status TEXT NOT NULL DEFAULT 'HISTORICAL_UNVERIFIED';

    UPDATE actions
    SET acting_principal_id = json_extract(payload_json, '$.acting_principal_id'),
        credential_id = json_extract(payload_json, '$.credential_id'),
        delegation_grant_id = json_extract(payload_json, '$.delegation_grant_id');

    UPDATE execution_attempts
    SET approval_id = json_extract(payload_json, '$.approval_id'),
        subject_principal_id = json_extract(payload_json, '$.subject_principal_id'),
        acting_principal_id = COALESCE(json_extract(payload_json, '$.acting_principal_id'), principal_id),
        execution_worker_principal_id = json_extract(payload_json, '$.execution_worker_principal_id'),
        tenant_id = (
            SELECT json_extract(actions.payload_json, '$.canonical_action.tenant_id')
            FROM actions WHERE actions.action_id = execution_attempts.action_id
        ),
        environment = (
            SELECT json_extract(actions.payload_json, '$.canonical_action.environment')
            FROM actions WHERE actions.action_id = execution_attempts.action_id
        ),
        adapter_id = json_extract(payload_json, '$.adapter_id'),
        adapter_capability_version = json_extract(payload_json, '$.adapter_capability_version'),
        policy_snapshot_hash = json_extract(payload_json, '$.policy_snapshot_hash'),
        registration_snapshot_hash = json_extract(payload_json, '$.registration_snapshot_hash'),
        resource_precondition_fingerprint = json_extract(payload_json, '$.resource_precondition_fingerprint'),
        attempt_number = COALESCE(json_extract(payload_json, '$.attempt_number'), 1),
        retry_authorization_id = json_extract(payload_json, '$.retry_authorization_id'),
        invocation_token = json_extract(payload_json, '$.invocation_token'),
        started_at = json_extract(payload_json, '$.started_at'),
        completed_at = json_extract(payload_json, '$.completed_at'),
        external_operation_id = json_extract(payload_json, '$.external_operation_id'),
        operation_occurred = json_extract(payload_json, '$.operation_occurred'),
        result_reference = json_extract(payload_json, '$.result_reference'),
        error_reference = json_extract(payload_json, '$.error_reference'),
        reconciliation_state = json_extract(payload_json, '$.reconciliation_state'),
        audit_stream_id = json_extract(payload_json, '$.audit_stream_id'),
        claim_event_id = json_extract(payload_json, '$.claim_event_id'),
        start_event_id = json_extract(payload_json, '$.start_event_id'),
        outcome_event_id = json_extract(payload_json, '$.outcome_event_id');

    CREATE UNIQUE INDEX idx_execution_invocation_token
        ON execution_attempts(invocation_token)
        WHERE invocation_token IS NOT NULL;
    CREATE UNIQUE INDEX idx_execution_scoped_idempotency
        ON execution_attempts(acting_principal_id, tenant_id, environment, execution_idempotency_key)
        WHERE acting_principal_id IS NOT NULL AND tenant_id IS NOT NULL AND environment IS NOT NULL;
    CREATE INDEX idx_execution_claim_state ON execution_attempts(claim_state, lease_expires_at);
    """,
}


_CROSS_THREAD_EXIT = (
    "SQLite transaction context was exited on a thread that did not enter it; "
    "its work was rolled back, the database lock was not released, and this "
    "database instance may remain unusable"
)


class SQLiteDatabase:
    """SQLite persistence over one shared connection.

    Thread-safety contract. The guarantees below cover transactions opened through
    ``SQLiteDatabase.transaction()`` and nothing else:

    * One instance may be shared across threads. Transactions opened through
      ``transaction()`` are serialized by a per-instance lock, so one such transaction
      cannot roll back, commit or absorb the work of another.
    * Waiting: a thread waits at most ``busy_timeout_ms`` for the per-instance lock,
      then gets ``PersistenceError("database busy")``. Once it holds the lock,
      ``BEGIN IMMEDIATE`` may wait up to ``busy_timeout_ms`` again for SQLite's file
      lock if another instance or process is writing, and then fails with
      ``PersistenceError("SQLite transaction could not begin")``. The worst case is
      therefore about twice ``busy_timeout_ms``. SQLite's own busy timeout is fixed
      when the connection opens; changing ``busy_timeout_ms`` afterwards changes only
      the lock wait.
    * Nested transactions on the same instance are rejected with
      ``NestedTransactionError`` before the connection is touched, so the outer
      transaction is left intact. ``close()`` inside the caller's own transaction is
      rejected the same way, and from other threads it waits like a transaction.
    * Async code must not hold a transaction across an ``await``; a second coroutine
      on the same thread would be rejected as nested.

    Caller obligations. These are not enforced, and breaking them voids the
    guarantees above:

    * The repositories object yielded by ``transaction()``, and its ``connection``,
      must not escape the ``with`` block. Using them afterwards runs statements outside
      the lock, where they can join, or be discarded with, another caller's
      transaction.
    * Never issue raw ``BEGIN``, ``COMMIT`` or ``ROLLBACK`` through the exposed
      connection. ``transaction()`` detects a transaction that ended early only at
      commit time, and cannot undo work a raw ``COMMIT`` has already made durable.
    * A transaction context must be entered and exited on the same thread. Exiting it
      on another thread raises ``PersistenceError``; its work is rolled back, not
      committed. The lock stays held by the entering thread, which only that thread
      could release, so this instance may remain unusable afterwards: later
      transactions and ``close()`` get ``PersistenceError("database busy")``. Nothing
      recovers the lock.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        busy_timeout_ms: int = 5_000,
        before_commit: Callable[[], None] | None = None,
    ) -> None:
        if busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms must be zero or a positive number of milliseconds")
        self.path = str(path)
        self.busy_timeout_ms = busy_timeout_ms
        self.before_commit = before_commit
        # An RLock records its owner inside acquire() itself, so cleanup can tell
        # whether this thread holds it even if an exception arrives immediately after
        # acquisition. Re-entry is never used: nesting is rejected before acquiring.
        self._transaction_lock = threading.RLock()
        with _DATABASE_INIT_LOCK:
            self._connection = self._connect()
            self._migrate()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.path,
            isolation_level=None,
            timeout=self.busy_timeout_ms / 1000,
            check_same_thread=False,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {self.busy_timeout_ms}")
        if self.path != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        return connection

    def _migrate(self) -> None:
        try:
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            current = self._connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
            ).fetchone()["version"]
            for version in range(current + 1, SCHEMA_VERSION + 1):
                try:
                    self._connection.execute("BEGIN IMMEDIATE")
                    for statement in MIGRATIONS[version].split(";"):
                        statement = statement.strip()
                        if statement:
                            self._connection.execute(statement)
                    self._connection.execute(
                        "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                        (version, datetime.now(timezone.utc).isoformat()),
                    )
                    if version == 2:
                        self._verify_migration_2()
                    if version == 4:
                        self._verify_migration_4()
                    self._connection.commit()
                except Exception as error:
                    self._connection.rollback()
                    raise MigrationError(f"migration {version} failed") from error
        except sqlite3.Error as error:
            raise MigrationError("database migration failed") from error

    def _verify_migration_2(self) -> None:
        guard = self._connection.execute(
            "SELECT legacy_row_count FROM migration_2_idempotency_guard WHERE guard_id = 1"
        ).fetchone()
        actual = self._connection.execute(
            "SELECT COUNT(*) AS count FROM idempotency_records_legacy"
        ).fetchone()
        if guard is None or actual is None or guard["legacy_row_count"] != actual["count"]:
            raise MigrationError("migration 2 did not preserve legacy idempotency records")
        legacy_columns = {
            row["name"]
            for row in self._connection.execute("PRAGMA table_info(idempotency_records_legacy)").fetchall()
        }
        required_legacy_columns = {
            "principal_id",
            "tenant_id",
            "endpoint",
            "idempotency_key",
            "request_hash",
            "result_id",
        }
        if not required_legacy_columns <= legacy_columns:
            raise MigrationError("migration 2 changed the legacy idempotency record shape")
        scoped_columns = {
            row["name"]
            for row in self._connection.execute("PRAGMA table_info(idempotency_records)").fetchall()
        }
        required_scoped_columns = {
            "acting_principal_id",
            "subject_principal_id",
            "tenant_id",
            "environment",
            "task_id",
            "operation",
            "idempotency_key",
        }
        if not required_scoped_columns <= scoped_columns:
            raise MigrationError("migration 2 did not create the scoped idempotency shape")

    def _verify_migration_4(self) -> None:
        columns = {
            row["name"]
            for row in self._connection.execute("PRAGMA table_info(execution_attempts)").fetchall()
        }
        required = {
            "approval_id",
            "acting_principal_id",
            "tenant_id",
            "environment",
            "adapter_id",
            "claim_token",
            "fencing_epoch",
            "lease_expires_at",
            "invocation_token",
            "operation_occurred",
            "authorization_binding_status",
        }
        if not required <= columns:
            raise MigrationError("migration 4 did not create execution binding columns")
        indexes = {
            row["name"]
            for row in self._connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        if not {"idx_execution_invocation_token", "idx_execution_scoped_idempotency"} <= indexes:
            raise MigrationError("migration 4 did not create execution uniqueness indexes")

    def _holds_lock(self) -> bool:
        # RLock._is_owned() is the ownership test threading.Condition relies on.
        return self._transaction_lock._is_owned()  # type: ignore[attr-defined]

    def _acquire_inside_cleanup(self) -> None:
        """Wait for the lock. Callers invoke this inside ``try`` and call ``_release_if_held``
        in its ``finally``, so an exception raised at any point after acquisition still
        releases the lock, and exactly once."""
        if not self._transaction_lock.acquire(timeout=self.busy_timeout_ms / 1000):
            raise PersistenceError("database busy")

    def _release_if_held(self) -> bool:
        """Release the lock if this thread owns it; return whether it did."""
        if self._holds_lock():
            self._transaction_lock.release()
            return True
        return False

    @contextmanager
    def transaction(self, before_commit: Callable[[], None] | None = None) -> Iterator["SQLiteRepositories"]:
        # Rejection of nesting and lock waits happen before the connection is touched.
        # This check must stay before the try below. Its finally releases whatever lock
        # this thread owns, so a rejected nested call that reached it would release the
        # outer transaction's lock.
        if self._holds_lock():
            raise NestedTransactionError("nested transaction on the same database")
        # Diagnostic only: release is decided by ownership, never by this flag, so an
        # interrupt between acquire() returning and the flag being set cannot leak the lock.
        acquired = False
        cross_thread_reported = False
        try:
            self._acquire_inside_cleanup()
            acquired = True
            repositories = SQLiteRepositories(self._connection)
            try:
                self._connection.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as error:
                # Our transaction never began, so there is nothing of ours to roll back.
                raise PersistenceError("SQLite transaction could not begin") from error
            try:
                yield repositories
                if not self._holds_lock():
                    # Exited on a thread that does not own this transaction: never commit.
                    cross_thread_reported = True
                    raise PersistenceError(_CROSS_THREAD_EXIT)
                if self.before_commit is not None:
                    self.before_commit()
                if before_commit is not None:
                    before_commit()
                if not self._connection.in_transaction:
                    raise PersistenceError("SQLite transaction ended before commit")
                self._connection.commit()
            except BaseException as error:
                try:
                    if self._connection.in_transaction:
                        self._connection.rollback()
                except sqlite3.Error:
                    pass
                if not isinstance(error, Exception) or isinstance(error, PersistenceError):
                    raise
                raise PersistenceError("SQLite transaction rolled back") from error
        finally:
            released = self._release_if_held()
            if acquired and not released and not cross_thread_reported:
                # Exited on another thread with an exception in flight. A non-owner cannot
                # release an RLock, so the lock is left held; report it, never hide it.
                raise PersistenceError(_CROSS_THREAD_EXIT)

    def close(self) -> None:
        # Never close the connection underneath an open transaction.
        # This check must stay before the try below, for the same reason as in
        # transaction(): its finally would release the open transaction's lock.
        if self._holds_lock():
            raise NestedTransactionError("close() called inside this thread's own transaction")
        try:
            self._acquire_inside_cleanup()
            self._connection.close()
        finally:
            self._release_if_held()

    def __enter__(self) -> "SQLiteDatabase":
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> None:
        self.close()


class SQLiteRepositories:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.principals = _PrincipalRepository(connection)
        self.credentials = _CredentialRepository(connection)
        self.delegations = _DelegationRepository(connection)
        self.tasks = _TaskRepository(connection)
        self.registrations = _RegistrationRepository(connection)
        self.actions = _ActionRepository(connection)
        self.decisions = _DecisionRepository(connection)
        self.approvals = _ApprovalRepository(connection)
        self.executions = _ExecutionAttemptRepository(connection)
        self.idempotency = _IdempotencyRepository(connection)
        self.policies = _PolicyRepository(connection)
        self.audit = _AuditEventRepository(connection)

    def persist_evaluation(
        self,
        action: ActionProposal,
        decision: DecisionRecord,
        approval: ApprovalRecord | None = None,
        idempotency: IdempotencyRecord | ScopedIdempotencyRecord | None = None,
        audit_events: tuple[AuditEventRecord, ...] = (),
    ) -> None:
        if decision.action_id != action.action_id or decision.action_fingerprint != action.action_fingerprint:
            raise PersistenceError("decision is not bound to the action")
        if approval is not None:
            if approval.binding.action_id != action.action_id:
                raise PersistenceError("approval is not bound to the action")
            if approval.binding.action_fingerprint != action.action_fingerprint:
                raise PersistenceError("approval fingerprint does not match action")
        if idempotency is not None and idempotency.result_id != action.action_id:
            raise PersistenceError("idempotency record does not reference the action")
        if idempotency is not None:
            existing = (
                self.idempotency.get_scoped(idempotency)
                if isinstance(idempotency, ScopedIdempotencyRecord)
                else self.idempotency.get(
                    idempotency.principal_id,
                    idempotency.tenant_id,
                    idempotency.endpoint,
                    idempotency.key,
                )
            )
            if existing is not None:
                if existing.request_hash != idempotency.request_hash:
                    raise IdempotencyConflictError("idempotency key reused with a different request")
                if existing.result_id != action.action_id:
                    raise PersistenceError("idempotency record references a different result")
                if self.actions.get(action.action_id) is None:
                    raise PersistenceError("idempotency record references a missing action")
                return
        self.actions.insert(action)
        self.decisions.insert(decision)
        if approval is not None:
            self.approvals.insert(approval)
        if idempotency is not None:
            if isinstance(idempotency, ScopedIdempotencyRecord):
                self.idempotency.get_or_create_scoped(idempotency)
            else:
                self.idempotency.get_or_create(idempotency)
        for event in audit_events:
            self.audit.append(event)

    def persist_execution_attempt(
        self,
        execution: ExecutionAttemptRecord,
        action: ActionProposal,
        decision: DecisionRecord,
        approval: ApprovalRecord | None = None,
        *,
        now_utc: datetime | None = None,
        audit_events: tuple[AuditEventRecord, ...] = (),
    ) -> None:
        stored_action = self.actions.get(action.action_id)
        stored_decision = self.decisions.get(decision.decision_id)
        stored_approval = self.approvals.get(approval.approval_id) if approval is not None else None
        if stored_action is None or stored_decision is None:
            raise AuthorizationPersistenceError("execution references missing authorization records")
        if approval is not None and stored_approval is None:
            raise AuthorizationPersistenceError("execution references a missing approval")
        action = stored_action
        decision = stored_decision
        approval = stored_approval
        now = now_utc or datetime.now(timezone.utc)
        if now.tzinfo is None or now.utcoffset() != timezone.utc.utcoffset(None):
            raise AuthorizationPersistenceError("execution freshness check requires a UTC timestamp")
        if any(
            value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None)
            for value in (action.expires_at, decision.expires_at)
        ):
            raise AuthorizationPersistenceError("authorization expiry is not valid UTC evidence")
        if action.expires_at != decision.expires_at:
            raise AuthorizationPersistenceError("action and decision expiry are inconsistent")
        evaluation_timestamps = (
            action.evaluation_started_at_utc,
            action.effective_expiry_utc,
            decision.evaluation_started_at_utc,
            decision.effective_expiry_utc,
        )
        if any(value is not None for value in evaluation_timestamps):
            if any(value is None for value in evaluation_timestamps) or any(
                value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None)
                for value in evaluation_timestamps
                if value is not None
            ):
                raise AuthorizationPersistenceError("evaluation expiry evidence is incomplete or not UTC")
            if (
                action.evaluation_started_at_utc != decision.evaluation_started_at_utc
                or action.effective_expiry_utc != decision.effective_expiry_utc
                or action.effective_expiry_utc != action.expires_at
                or action.effective_expiry_utc < action.evaluation_started_at_utc
            ):
                raise AuthorizationPersistenceError("evaluation expiry evidence is inconsistent")
        if now >= action.expires_at or now >= decision.expires_at:
            raise AuthorizationPersistenceError("authorization decision is expired")
        if action.state != ActionState.AUTHORIZED:
            raise AuthorizationPersistenceError("execution requires an AUTHORIZED action")
        if decision.action_id != action.action_id or decision.action_fingerprint != action.action_fingerprint:
            raise AuthorizationPersistenceError("decision is not bound to the action")
        if decision.authorization_binding_hash != action.authorization_binding_hash:
            raise AuthorizationPersistenceError("authorization binding is inconsistent")
        if decision.applicability != DecisionApplicability.APPLICABLE:
            raise AuthorizationPersistenceError("decision is not applicable")
        if decision.outcome.value == "DENY" or decision.outcome.value == "DEFER":
            raise AuthorizationPersistenceError("denied or deferred decisions cannot execute")
        if decision.outcome.value == "REQUIRE_APPROVAL":
            if approval is None or approval.state.value != "APPROVED":
                raise AuthorizationPersistenceError("approval is required before execution")
        elif approval is not None:
            raise AuthorizationPersistenceError("approval is inconsistent with an approval-free decision")
        if approval is not None:
            if approval.binding.expires_at.tzinfo is None or approval.binding.expires_at.utcoffset() != timezone.utc.utcoffset(None):
                raise AuthorizationPersistenceError("approval expiry is not valid UTC evidence")
            if now >= approval.binding.expires_at:
                raise AuthorizationPersistenceError("approval is expired")
            if execution.approval_id != approval.approval_id:
                raise AuthorizationPersistenceError("execution is not bound to the approval")
            if approval.binding.action_id != action.action_id:
                raise AuthorizationPersistenceError("approval is not bound to the action")
            if approval.binding.action_fingerprint != action.action_fingerprint:
                raise AuthorizationPersistenceError("approval fingerprint does not match action")
            if approval.binding.policy_snapshot_hash != decision.policy_snapshot_hash:
                raise AuthorizationPersistenceError("approval policy binding does not match decision")
            if approval.authority_policy_version_id != approval.binding.authority_policy_version_id:
                raise AuthorizationPersistenceError("approval authority binding is inconsistent")
            if approval.binding.expires_at != action.expires_at:
                raise AuthorizationPersistenceError("approval expiry is inconsistent with action")
        if execution.action_id != action.action_id:
            raise AuthorizationPersistenceError("execution is not bound to the action")
        if execution.decision_id != decision.decision_id:
            raise AuthorizationPersistenceError("execution is not bound to the decision")
        if execution.action_fingerprint != action.action_fingerprint:
            raise AuthorizationPersistenceError("execution fingerprint does not match action")
        if execution.subject_principal_id != action.canonical_action.subject_principal_id:
            raise AuthorizationPersistenceError("execution subject does not match action subject")
        self.actions.compare_and_set_state(
            action.action_id,
            expected_state=ActionState.AUTHORIZED,
            expected_version=action.row_version,
            new_state=ActionState.EXECUTION_PENDING,
        )
        self.decisions.compare_and_set_applicability(
            decision.decision_id,
            expected=DecisionApplicability.APPLICABLE,
            new=DecisionApplicability.CONSUMED,
            expected_version=decision.row_version,
        )
        self.executions.insert(execution)
        for event in audit_events:
            self.audit.append(event)


def _insert(connection: sqlite3.Connection, query: str, params: tuple[Any, ...]) -> None:
    try:
        connection.execute(query, params)
    except sqlite3.IntegrityError as error:
        if "UNIQUE constraint failed" in str(error):
            raise UniqueConstraintError("durable uniqueness constraint failed") from error
        raise PersistenceError("durable foreign-key or check constraint failed") from error
    except sqlite3.Error as error:
        raise PersistenceError("SQLite write failed") from error


class _PrincipalRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, principal: Principal) -> None:
        _insert(
            self.connection,
            "INSERT INTO principals(principal_id, payload_json) VALUES (?, ?)",
            (principal.principal_id, _dump(principal)),
        )

    def get(self, principal_id: str) -> Principal | None:
        row = self.connection.execute(
            "SELECT payload_json, row_version FROM principals WHERE principal_id = ?", (principal_id,)
        ).fetchone()
        return (
            _load(Principal, row["payload_json"]).model_copy(update={"row_version": row["row_version"]})
            if row
            else None
        )

    def compare_and_set(self, principal: Principal, *, expected_version: int) -> int:
        new_version = expected_version + 1
        updated = principal.model_copy(update={"row_version": new_version})
        cursor = self.connection.execute(
            "UPDATE principals SET row_version = ?, payload_json = ? WHERE principal_id = ? AND row_version = ?",
            (new_version, _dump(updated), principal.principal_id, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale principal update: {principal.principal_id}")
        return new_version


class _CredentialRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, credential: Credential) -> None:
        _insert(
            self.connection,
            "INSERT INTO credentials(credential_id, principal_id, status, payload_json) VALUES (?, ?, ?, ?)",
            (credential.credential_id, credential.principal_id, credential.status, _dump(credential)),
        )

    def get(self, credential_id: str) -> Credential | None:
        row = self.connection.execute(
            "SELECT payload_json, row_version FROM credentials WHERE credential_id = ?", (credential_id,)
        ).fetchone()
        return (
            _load(Credential, row["payload_json"]).model_copy(update={"row_version": row["row_version"]})
            if row
            else None
        )

    def list_for_principal(self, principal_id: str) -> list[Credential]:
        rows = self.connection.execute(
            "SELECT payload_json, row_version FROM credentials WHERE principal_id = ?",
            (principal_id,),
        ).fetchall()
        return [
            _load(Credential, row["payload_json"]).model_copy(update={"row_version": row["row_version"]})
            for row in rows
        ]

    def compare_and_set(self, credential: Credential, *, expected_version: int) -> int:
        new_version = expected_version + 1
        updated = credential.model_copy(update={"row_version": new_version})
        cursor = self.connection.execute(
            "UPDATE credentials SET row_version = ?, payload_json = ? WHERE credential_id = ? AND row_version = ?",
            (new_version, _dump(updated), credential.credential_id, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale credential update: {credential.credential_id}")
        return new_version


class _DelegationRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, grant: DelegationGrant) -> None:
        _insert(
            self.connection,
            "INSERT INTO delegations(grant_id, subject_principal_id, acting_principal_id, payload_json) VALUES (?, ?, ?, ?)",
            (grant.grant_id, grant.subject_principal_id, grant.acting_principal_id, _dump(grant)),
        )

    def get(self, grant_id: str) -> DelegationGrant | None:
        row = self.connection.execute(
            "SELECT payload_json, row_version FROM delegations WHERE grant_id = ?", (grant_id,)
        ).fetchone()
        return (
            _load(DelegationGrant, row["payload_json"]).model_copy(update={"row_version": row["row_version"]})
            if row
            else None
        )

    def compare_and_set(self, grant: DelegationGrant, *, expected_version: int) -> int:
        new_version = expected_version + 1
        updated = grant.model_copy(update={"row_version": new_version})
        cursor = self.connection.execute(
            "UPDATE delegations SET row_version = ?, payload_json = ? WHERE grant_id = ? AND row_version = ?",
            (new_version, _dump(updated), grant.grant_id, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale delegation update: {grant.grant_id}")
        return new_version


class _TaskRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, task: TaskRecord) -> None:
        _insert(
            self.connection,
            "INSERT INTO tasks(task_id, subject_principal_id, tenant_id, environment, state, row_version, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                task.task_id,
                task.subject_principal_id,
                task.tenant_id,
                task.environment,
                task.state,
                task.row_version,
                _dump(task),
            ),
        )

    def get(self, task_id: str) -> TaskRecord | None:
        row = self.connection.execute(
            "SELECT payload_json, state, row_version FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        return (
            _load(TaskRecord, row["payload_json"]).model_copy(
                update={"state": TaskState(row["state"]), "row_version": row["row_version"]}
            )
            if row
            else None
        )

    def compare_and_set_state(
        self,
        task_id: str,
        *,
        expected_state: TaskState,
        expected_version: int,
        new_state: TaskState,
    ) -> int:
        cursor = self.connection.execute(
            "UPDATE tasks SET state = ?, row_version = row_version + 1, payload_json = json_set(payload_json, '$.state', ?, '$.row_version', ?) WHERE task_id = ? AND state = ? AND row_version = ?",
            (
                new_state,
                new_state,
                expected_version + 1,
                task_id,
                expected_state,
                expected_version,
            ),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale task update: {task_id}")
        return expected_version + 1


class _RegistrationRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert_agent(self, registration: AgentRegistrationVersion) -> None:
        _insert(
            self.connection,
            "INSERT INTO agent_registration_versions(version_id, agent_id, status, content_hash, payload_json) VALUES (?, ?, ?, ?, ?)",
            (
                registration.version_id,
                registration.agent_id,
                registration.status,
                registration.content_hash,
                _dump(registration),
            ),
        )

    def insert_tool(self, registration: ToolOperationRegistrationVersion) -> None:
        _insert(
            self.connection,
            "INSERT INTO tool_operation_registration_versions(version_id, tool_id, operation, status, adapter_capability_version, content_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                registration.version_id,
                registration.tool_id,
                registration.operation,
                registration.status,
                registration.adapter_capability_version,
                registration.content_hash,
                _dump(registration),
            ),
        )

    def get_agent(self, version_id: str) -> AgentRegistrationVersion | None:
        row = self.connection.execute(
            "SELECT payload_json, row_version FROM agent_registration_versions WHERE version_id = ?", (version_id,)
        ).fetchone()
        return (
            _load(AgentRegistrationVersion, row["payload_json"]).model_copy(
                update={"row_version": row["row_version"]}
            )
            if row
            else None
        )

    def compare_and_set_agent(
        self, registration: AgentRegistrationVersion, *, expected_version: int
    ) -> int:
        new_version = expected_version + 1
        updated = registration.model_copy(update={"row_version": new_version})
        cursor = self.connection.execute(
            "UPDATE agent_registration_versions SET row_version = ?, payload_json = ? WHERE version_id = ? AND row_version = ?",
            (new_version, _dump(updated), registration.version_id, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale agent registration update: {registration.version_id}")
        return new_version

    def get_tool(self, version_id: str) -> ToolOperationRegistrationVersion | None:
        row = self.connection.execute(
            "SELECT payload_json, row_version FROM tool_operation_registration_versions WHERE version_id = ?",
            (version_id,),
        ).fetchone()
        return (
            _load(ToolOperationRegistrationVersion, row["payload_json"]).model_copy(
                update={"row_version": row["row_version"]}
            )
            if row
            else None
        )

    def compare_and_set_tool(
        self, registration: ToolOperationRegistrationVersion, *, expected_version: int
    ) -> int:
        new_version = expected_version + 1
        updated = registration.model_copy(update={"row_version": new_version})
        cursor = self.connection.execute(
            "UPDATE tool_operation_registration_versions SET row_version = ?, payload_json = ? WHERE version_id = ? AND row_version = ?",
            (new_version, _dump(updated), registration.version_id, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale tool registration update: {registration.version_id}")
        return new_version


class _ActionRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, action: ActionProposal) -> None:
        try:
            self.connection.execute(
                "INSERT INTO actions(action_id, action_fingerprint, state, row_version, expires_at, payload_json, acting_principal_id, credential_id, delegation_grant_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    action.action_id,
                    action.action_fingerprint,
                    action.state,
                    action.row_version,
                    _iso(action.expires_at),
                    _dump(action),
                    action.acting_principal_id,
                    action.credential_id,
                    action.delegation_grant_id,
                ),
            )
        except sqlite3.IntegrityError as error:
            if "actions.action_fingerprint" in str(error):
                raise ActionFingerprintCollisionError("action fingerprint is already registered") from error
            if "UNIQUE constraint failed" in str(error):
                raise UniqueConstraintError("durable uniqueness constraint failed") from error
            raise PersistenceError("durable action constraint failed") from error

    def get(self, action_id: str) -> ActionProposal | None:
        row = self.connection.execute(
            "SELECT payload_json, state, row_version FROM actions WHERE action_id = ?", (action_id,)
        ).fetchone()
        return (
            _load(ActionProposal, row["payload_json"]).model_copy(
                update={"state": ActionState(row["state"]), "row_version": row["row_version"]}
            )
            if row
            else None
        )

    def get_by_fingerprint(self, action_fingerprint: str) -> ActionProposal | None:
        row = self.connection.execute(
            "SELECT payload_json, state, row_version FROM actions WHERE action_fingerprint = ?",
            (action_fingerprint,),
        ).fetchone()
        return (
            _load(ActionProposal, row["payload_json"]).model_copy(
                update={"state": ActionState(row["state"]), "row_version": row["row_version"]}
            )
            if row
            else None
        )

    def compare_and_set_state(
        self,
        action_id: str,
        *,
        expected_state: ActionState,
        expected_version: int,
        new_state: ActionState,
    ) -> int:
        cursor = self.connection.execute(
            "UPDATE actions SET state = ?, row_version = row_version + 1, payload_json = json_set(payload_json, '$.state', ?, '$.row_version', ?) WHERE action_id = ? AND state = ? AND row_version = ?",
            (new_state, new_state, expected_version + 1, action_id, expected_state, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale action update: {action_id}")
        return expected_version + 1


class _DecisionRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, decision: DecisionRecord) -> None:
        _insert(
            self.connection,
            "INSERT INTO decisions(decision_id, action_id, action_fingerprint, applicability, expires_at, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                decision.decision_id,
                decision.action_id,
                decision.action_fingerprint,
                decision.applicability,
                _iso(decision.expires_at),
                _dump(decision),
            ),
        )

    def get(self, decision_id: str) -> DecisionRecord | None:
        row = self.connection.execute(
            "SELECT payload_json, applicability, row_version FROM decisions WHERE decision_id = ?",
            (decision_id,),
        ).fetchone()
        return (
            _load(DecisionRecord, row["payload_json"]).model_copy(
                update={
                    "applicability": DecisionApplicability(row["applicability"]),
                    "row_version": row["row_version"],
                }
            )
            if row
            else None
        )

    def get_for_action(self, action_id: str) -> DecisionRecord | None:
        row = self.connection.execute(
            "SELECT decision_id FROM decisions WHERE action_id = ? ORDER BY rowid DESC LIMIT 1",
            (action_id,),
        ).fetchone()
        return self.get(row["decision_id"]) if row else None

    def compare_and_set_applicability(
        self,
        decision_id: str,
        *,
        expected: DecisionApplicability,
        new: DecisionApplicability,
        expected_version: int,
    ) -> int:
        cursor = self.connection.execute(
            "UPDATE decisions SET applicability = ?, row_version = row_version + 1, payload_json = json_set(payload_json, '$.applicability', ?, '$.row_version', ?) WHERE decision_id = ? AND applicability = ? AND row_version = ?",
            (new, new, expected_version + 1, decision_id, expected, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale decision update: {decision_id}")
        return expected_version + 1


class _ApprovalRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert(self, approval: ApprovalRecord) -> None:
        _insert(
            self.connection,
            "INSERT INTO approvals(approval_id, action_id, action_fingerprint, state, expires_at, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                approval.approval_id,
                approval.binding.action_id,
                approval.binding.action_fingerprint,
                approval.state,
                _iso(approval.binding.expires_at),
                _dump(approval),
            ),
        )

    def get(self, approval_id: str) -> ApprovalRecord | None:
        row = self.connection.execute(
            "SELECT payload_json, state, row_version FROM approvals WHERE approval_id = ?", (approval_id,)
        ).fetchone()
        return (
            _load(ApprovalRecord, row["payload_json"]).model_copy(
                update={"state": ApprovalState(row["state"]), "row_version": row["row_version"]}
            )
            if row
            else None
        )

    def get_for_action(self, action_id: str) -> ApprovalRecord | None:
        row = self.connection.execute(
            "SELECT approval_id FROM approvals WHERE action_id = ? ORDER BY rowid DESC LIMIT 1",
            (action_id,),
        ).fetchone()
        return self.get(row["approval_id"]) if row else None

    def compare_and_set_state(
        self,
        approval_id: str,
        *,
        expected: ApprovalState,
        new: ApprovalState,
        expected_version: int,
    ) -> int:
        cursor = self.connection.execute(
            "UPDATE approvals SET state = ?, row_version = row_version + 1, payload_json = json_set(payload_json, '$.state', ?, '$.row_version', ?) WHERE approval_id = ? AND state = ? AND row_version = ?",
            (new, new, expected_version + 1, approval_id, expected, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale approval update: {approval_id}")
        return expected_version + 1


class _ExecutionAttemptRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.actions = _ActionRepository(connection)

    @staticmethod
    def _load_row(row: sqlite3.Row) -> ExecutionAttemptRecord:
        updates: dict[str, Any] = {
            "state": ExecutionState(row["state"]),
            "row_version": row["row_version"],
        }
        for field in (
            "claim_state",
            "authorization_binding_status",
            "fencing_epoch",
            "worker_id",
            "claim_token",
            "audit_stream_id",
            "claim_event_id",
            "start_event_id",
            "outcome_event_id",
        ):
            if row[field] is not None:
                updates[field] = row[field]
        for field in ("lease_expires_at", "claimed_at", "last_heartbeat_at", "started_at", "completed_at"):
            if row[field] is not None:
                updates[field] = datetime.fromisoformat(row[field])
        if row["operation_occurred"] is not None:
            updates["operation_occurred"] = bool(row["operation_occurred"])
        return _load(ExecutionAttemptRecord, row["payload_json"]).model_copy(update=updates)

    def insert(self, execution: ExecutionAttemptRecord) -> None:
        _insert(
            self.connection,
            """
            INSERT INTO execution_attempts(
                execution_attempt_id, execution_id, action_id, decision_id, principal_id,
                execution_idempotency_key, action_fingerprint, state, payload_json,
                approval_id, subject_principal_id, acting_principal_id,
                execution_worker_principal_id, tenant_id, environment, adapter_id,
                adapter_capability_version, policy_snapshot_hash, registration_snapshot_hash,
                resource_precondition_fingerprint, worker_id, claim_token, fencing_epoch,
                claim_state, claimed_at, lease_expires_at, last_heartbeat_at,
                attempt_number, retry_authorization_id, invocation_token, started_at,
                completed_at, external_operation_id, operation_occurred, result_reference,
                error_reference, reconciliation_state, audit_stream_id, claim_event_id,
                start_event_id, outcome_event_id, authorization_binding_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                execution.execution_attempt_id,
                execution.execution_id,
                execution.action_id,
                execution.decision_id,
                execution.subject_principal_id,
                execution.execution_idempotency_key,
                execution.action_fingerprint,
                execution.state,
                _dump(execution),
                execution.approval_id,
                execution.subject_principal_id,
                execution.acting_principal_id,
                execution.execution_worker_principal_id,
                execution.tenant_id,
                execution.environment,
                execution.adapter_id,
                execution.adapter_capability_version,
                execution.policy_snapshot_hash,
                execution.registration_snapshot_hash,
                execution.resource_precondition_fingerprint,
                execution.worker_id,
                execution.claim_token,
                execution.fencing_epoch,
                execution.claim_state,
                _iso(execution.claimed_at),
                _iso(execution.lease_expires_at),
                _iso(execution.last_heartbeat_at),
                execution.attempt_number,
                execution.retry_authorization_id,
                execution.invocation_token,
                _iso(execution.started_at),
                _iso(execution.completed_at),
                execution.external_operation_id,
                None if execution.operation_occurred is None else int(execution.operation_occurred),
                execution.result_reference,
                execution.error_reference,
                execution.reconciliation_state,
                execution.audit_stream_id,
                execution.claim_event_id,
                execution.start_event_id,
                execution.outcome_event_id,
                execution.authorization_binding_status,
            ),
        )

    def get(self, execution_attempt_id: str) -> ExecutionAttemptRecord | None:
        row = self.connection.execute(
            "SELECT * FROM execution_attempts WHERE execution_attempt_id = ?",
            (execution_attempt_id,),
        ).fetchone()
        return self._load_row(row) if row else None

    def get_by_idempotency_key(
        self, principal_id: str, execution_idempotency_key: str
    ) -> ExecutionAttemptRecord | None:
        row = self.connection.execute(
            "SELECT * FROM execution_attempts WHERE principal_id = ? AND execution_idempotency_key = ?",
            (principal_id, execution_idempotency_key),
        ).fetchone()
        return self._load_row(row) if row else None

    def get_by_scoped_idempotency_key(
        self,
        acting_principal_id: str,
        tenant_id: str,
        environment: str,
        execution_idempotency_key: str,
    ) -> ExecutionAttemptRecord | None:
        row = self.connection.execute(
            """
            SELECT *
            FROM execution_attempts
            WHERE acting_principal_id = ? AND tenant_id = ?
              AND environment = ? AND execution_idempotency_key = ?
            """,
            (acting_principal_id, tenant_id, environment, execution_idempotency_key),
        ).fetchone()
        return self._load_row(row) if row else None

    def compare_and_set_state(
        self,
        execution_attempt_id: str,
        *,
        expected: ExecutionState,
        new: ExecutionState,
        expected_version: int,
    ) -> int:
        cursor = self.connection.execute(
            "UPDATE execution_attempts SET state = ?, row_version = row_version + 1, payload_json = json_set(payload_json, '$.state', ?, '$.row_version', ?) WHERE execution_attempt_id = ? AND state = ? AND row_version = ?",
            (new, new, expected_version + 1, execution_attempt_id, expected, expected_version),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale execution update: {execution_attempt_id}")
        return expected_version + 1

    def record_fence_registration(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        fencing_epoch: int,
        lease_expires_at: datetime,
    ) -> int:
        current = self.get(execution_attempt_id)
        if current is None:
            raise PersistenceError(f"execution attempt not found: {execution_attempt_id}")
        updated = current.model_copy(
            update={"fencing_epoch": fencing_epoch, "lease_expires_at": lease_expires_at}
        )
        cursor = self.connection.execute(
            """
            UPDATE execution_attempts
            SET fencing_epoch = ?, lease_expires_at = ?, row_version = row_version + 1,
                payload_json = ?
            WHERE execution_attempt_id = ? AND state = ? AND row_version = ?
            """,
            (
                fencing_epoch,
                _iso(lease_expires_at),
                _dump(updated),
                execution_attempt_id,
                ExecutionState.NOT_STARTED,
                expected_version,
            ),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale fence registration: {execution_attempt_id}")
        return expected_version + 1

    def record_pre_invocation_outcome(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        new: ExecutionState,
        operation_occurred: bool | None,
        error_reference: str,
        now_utc: datetime | None = None,
    ) -> int:
        if new not in {ExecutionState.FAILED, ExecutionState.OUTCOME_UNKNOWN}:
            raise PersistenceError("invalid pre-invocation outcome")
        current = self.get(execution_attempt_id)
        if current is None:
            raise PersistenceError(f"execution attempt not found: {execution_attempt_id}")
        action = self.actions.get(current.action_id)
        if action is None:
            raise PersistenceError(f"action not found: {current.action_id}")
        new_action_state = ActionState.FAILED if new == ExecutionState.FAILED else ActionState.OUTCOME_UNKNOWN
        self.actions.compare_and_set_state(
            action.action_id,
            expected_state=ActionState.EXECUTION_PENDING,
            expected_version=action.row_version,
            new_state=new_action_state,
        )
        completed_at = now_utc or datetime.now(timezone.utc)
        updated = current.model_copy(
            update={
                "state": new,
                "row_version": expected_version + 1,
                "claim_state": "RESOLVED",
                "completed_at": completed_at,
                "operation_occurred": operation_occurred,
                "error_reference": error_reference,
            }
        )
        cursor = self.connection.execute(
            """
            UPDATE execution_attempts
            SET state = ?, row_version = ?, claim_state = ?, completed_at = ?,
                operation_occurred = ?, error_reference = ?, payload_json = ?
            WHERE execution_attempt_id = ? AND state = ? AND row_version = ?
            """,
            (
                new,
                expected_version + 1,
                "RESOLVED",
                _iso(completed_at),
                None if operation_occurred is None else int(operation_occurred),
                error_reference,
                _dump(updated),
                execution_attempt_id,
                ExecutionState.NOT_STARTED,
                expected_version,
            ),
        )
        if cursor.rowcount != 1:
            raise StaleUpdateError(f"stale pre-invocation outcome: {execution_attempt_id}")
        return expected_version + 1

    def claim(
        self,
        execution_attempt_id: str,
        *,
        expected_version: int,
        now_utc: datetime | None = None,
    ) -> int:
        execution = self.get(execution_attempt_id)
        if execution is None:
            raise PersistenceError(f"execution attempt not found: {execution_attempt_id}")
        action = self.actions.get(execution.action_id)
        if action is None:
            raise PersistenceError(f"action not found: {execution.action_id}")
        self.actions.compare_and_set_state(
            action.action_id,
            expected_state=ActionState.EXECUTION_PENDING,
            expected_version=action.row_version,
            new_state=ActionState.EXECUTING,
        )
        new_version = self.compare_and_set_state(
            execution_attempt_id,
            expected=ExecutionState.NOT_STARTED,
            new=ExecutionState.EXECUTING,
            expected_version=expected_version,
        )
        started_at = now_utc or datetime.now(timezone.utc)
        updated = self.get(execution_attempt_id)
        if updated is None:
            raise PersistenceError(f"execution attempt not found: {execution_attempt_id}")
        updated = updated.model_copy(
            update={"started_at": started_at, "claim_state": "DISPATCHED"}
        )
        self.connection.execute(
            "UPDATE execution_attempts SET claim_state = ?, started_at = ?, payload_json = ? WHERE execution_attempt_id = ? AND row_version = ?",
            ("DISPATCHED", _iso(started_at), _dump(updated), execution_attempt_id, new_version),
        )
        return new_version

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
    ) -> int:
        current = self.get(execution_attempt_id)
        if current is None:
            raise PersistenceError(f"execution attempt not found: {execution_attempt_id}")
        if current.state == ExecutionState.OUTCOME_UNKNOWN and not reconciled:
            raise PersistenceError("unknown outcome requires reconciliation to resolve")
        if current.state not in {ExecutionState.NOT_STARTED, ExecutionState.EXECUTING, ExecutionState.OUTCOME_UNKNOWN}:
            raise StaleUpdateError(f"execution outcome is not mutable: {execution_attempt_id}")
        if current.state == ExecutionState.NOT_STARTED and not reconciled:
            raise StaleUpdateError(f"execution outcome is not mutable: {execution_attempt_id}")
        action = self.actions.get(current.action_id)
        if action is None:
            raise PersistenceError(f"action not found: {current.action_id}")
        expected_action_state = {
            ExecutionState.NOT_STARTED: ActionState.EXECUTION_PENDING,
            ExecutionState.EXECUTING: ActionState.EXECUTING,
            ExecutionState.OUTCOME_UNKNOWN: ActionState.OUTCOME_UNKNOWN,
        }[current.state]
        if new == ExecutionState.SUCCEEDED:
            new_action_state = ActionState.SUCCEEDED
        elif new == ExecutionState.FAILED:
            new_action_state = ActionState.FAILED
        elif new == ExecutionState.OUTCOME_UNKNOWN:
            new_action_state = ActionState.OUTCOME_UNKNOWN
        else:
            raise PersistenceError(f"invalid observed outcome: {new}")
        self.actions.compare_and_set_state(
            action.action_id,
            expected_state=expected_action_state,
            expected_version=action.row_version,
            new_state=new_action_state,
        )
        new_version = self.compare_and_set_state(
            execution_attempt_id,
            expected=current.state,
            new=new,
            expected_version=expected_version,
        )
        updated = current.model_copy(
            update={
                "state": new,
                "row_version": new_version,
                "completed_at": now_utc or datetime.now(timezone.utc),
                "claim_state": "RESOLVED",
                "reconciliation_state": (
                    ReconciliationState.SUCCEEDED
                    if reconciled and new == ExecutionState.SUCCEEDED
                    else ReconciliationState.FAILED
                    if reconciled and new == ExecutionState.FAILED
                    else ReconciliationState.AVAILABLE
                    if new == ExecutionState.OUTCOME_UNKNOWN
                    else current.reconciliation_state
                ),
                "operation_occurred": operation_occurred,
                "result_reference": result_reference,
                "error_reference": error_reference,
            }
        )
        self.connection.execute(
            """
            UPDATE execution_attempts
            SET completed_at = ?, operation_occurred = ?, result_reference = ?,
                error_reference = ?, claim_state = ?, reconciliation_state = ?, payload_json = ?
            WHERE execution_attempt_id = ? AND row_version = ?
            """,
            (
                _iso(updated.completed_at),
                None if operation_occurred is None else int(operation_occurred),
                result_reference,
                error_reference,
                "RESOLVED",
                updated.reconciliation_state,
                _dump(updated),
                execution_attempt_id,
                new_version,
            ),
        )
        return new_version


class _IdempotencyRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def get(
        self, principal_id: str, tenant_id: str, endpoint: str, key: str
    ) -> IdempotencyRecord | None:
        row = self.connection.execute(
            "SELECT * FROM idempotency_records_legacy WHERE principal_id = ? AND tenant_id = ? AND endpoint = ? AND idempotency_key = ?",
            (principal_id, tenant_id, endpoint, key),
        ).fetchone()
        return (
            IdempotencyRecord(
                principal_id=row["principal_id"],
                tenant_id=row["tenant_id"],
                endpoint=row["endpoint"],
                key=row["idempotency_key"],
                request_hash=row["request_hash"],
                result_type=row["result_type"],
                result_id=row["result_id"],
                created_at=datetime.fromisoformat(row["created_at"]),
                expires_at=datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            )
            if row
            else None
        )

    def get_or_create(self, record: IdempotencyRecord) -> IdempotencyRecord:
        existing = self.get(record.principal_id, record.tenant_id, record.endpoint, record.key)
        if existing is not None:
            if existing.request_hash != record.request_hash:
                raise IdempotencyConflictError("idempotency key reused with a different request")
            return existing
        try:
            self.connection.execute(
                "INSERT INTO idempotency_records_legacy(principal_id, tenant_id, endpoint, idempotency_key, request_hash, result_type, result_id, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.principal_id,
                    record.tenant_id,
                    record.endpoint,
                    record.key,
                    record.request_hash,
                    record.result_type,
                    record.result_id,
                    _iso(record.created_at),
                    _iso(record.expires_at),
                ),
            )
        except sqlite3.IntegrityError as error:
            raise PersistenceError("idempotency insert conflicted") from error
        return record

    def get_scoped(self, record: ScopedIdempotencyRecord) -> ScopedIdempotencyRecord | None:
        row = self.connection.execute(
            """
            SELECT * FROM idempotency_records
            WHERE acting_principal_id = ? AND subject_principal_id = ?
              AND tenant_id = ? AND environment = ? AND task_id = ?
              AND operation = ? AND endpoint = ? AND idempotency_key = ?
            """,
            (
                record.acting_principal_id,
                record.subject_principal_id,
                record.tenant_id,
                record.environment,
                record.task_id,
                record.operation,
                record.endpoint,
                record.key,
            ),
        ).fetchone()
        return self._scoped_from_row(row) if row else None

    def get_or_create_scoped(self, record: ScopedIdempotencyRecord) -> ScopedIdempotencyRecord:
        existing = self.get_scoped(record)
        if existing is not None:
            if existing.request_hash != record.request_hash:
                raise IdempotencyConflictError("idempotency key reused with a different request")
            if existing.result_id != record.result_id:
                raise PersistenceError("scoped idempotency record references a different result")
            return existing
        try:
            self.connection.execute(
                """
                INSERT INTO idempotency_records(
                    acting_principal_id, subject_principal_id, tenant_id, environment,
                    task_id, operation, endpoint, idempotency_key, request_hash,
                    result_type, result_id, created_at, expires_at, scope_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.acting_principal_id,
                    record.subject_principal_id,
                    record.tenant_id,
                    record.environment,
                    record.task_id,
                    record.operation,
                    record.endpoint,
                    record.key,
                    record.request_hash,
                    record.result_type,
                    record.result_id,
                    _iso(record.created_at),
                    _iso(record.expires_at),
                    record.scope_version,
                ),
            )
        except sqlite3.IntegrityError as error:
            raise PersistenceError("scoped idempotency insert conflicted") from error
        return record

    @staticmethod
    def _scoped_from_row(row: sqlite3.Row) -> ScopedIdempotencyRecord:
        return ScopedIdempotencyRecord(
            acting_principal_id=row["acting_principal_id"],
            subject_principal_id=row["subject_principal_id"],
            tenant_id=row["tenant_id"],
            environment=row["environment"],
            task_id=row["task_id"],
            operation=row["operation"],
            endpoint=row["endpoint"],
            key=row["idempotency_key"],
            request_hash=row["request_hash"],
            result_type=row["result_type"],
            result_id=row["result_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            scope_version=row["scope_version"],
        )


class _PolicyRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def insert_version(self, version: PolicyVersion) -> None:
        _insert(
            self.connection,
            "INSERT INTO policy_versions(policy_version_id, policy_id, tenant_id, environment, content_hash, created_at, created_by, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                version.version_id,
                version.policy_id,
                version.tenant_id,
                version.environment,
                version.content_hash,
                _iso(version.created_at),
                version.created_by,
                _dump(version),
            ),
        )

    def get_version(self, version_id: str) -> PolicyVersion | None:
        row = self.connection.execute(
            "SELECT payload_json FROM policy_versions WHERE policy_version_id = ?", (version_id,)
        ).fetchone()
        return _load(PolicyVersion, row["payload_json"]) if row else None

    def get_active_version(self, tenant_id: str, environment: str) -> PolicyVersion | None:
        row = self.connection.execute(
            """
            SELECT v.payload_json
            FROM policy_activations a
            JOIN policy_versions v ON v.policy_version_id = a.policy_version_id
            WHERE a.tenant_id = ? AND a.environment = ?
            ORDER BY a.activation_sequence DESC LIMIT 1
            """,
            (tenant_id, environment),
        ).fetchone()
        return _load(PolicyVersion, row["payload_json"]) if row else None

    def activate(
        self,
        *,
        activation_id: str,
        policy_version_id: str,
        tenant_id: str,
        environment: str,
        activated_at: datetime,
        activated_by: str,
    ) -> PolicyActivation:
        version = self.get_version(policy_version_id)
        if version is None:
            raise PersistenceError(f"policy version not found: {policy_version_id}")
        if version.tenant_id != tenant_id or version.environment != environment:
            raise PersistenceError("policy activation scope does not match policy version")
        previous = self.connection.execute(
            """
            SELECT policy_version_id FROM policy_activations
            WHERE tenant_id = ? AND environment = ?
            ORDER BY activation_sequence DESC LIMIT 1
            """,
            (tenant_id, environment),
        ).fetchone()
        sequence = self.connection.execute(
            """
            SELECT COALESCE(MAX(activation_sequence), 0) + 1 AS next_sequence
            FROM policy_activations WHERE tenant_id = ? AND environment = ?
            """,
            (tenant_id, environment),
        ).fetchone()["next_sequence"]
        activation = PolicyActivation(
            activation_id=activation_id,
            policy_version_id=policy_version_id,
            tenant_id=tenant_id,
            environment=environment,
            activation_sequence=sequence,
            activated_at=activated_at,
            activated_by=activated_by,
            predecessor_version_id=previous["policy_version_id"] if previous else None,
        )
        _insert(
            self.connection,
            "INSERT INTO policy_activations(activation_id, policy_version_id, tenant_id, environment, activation_sequence, activated_at, activated_by, predecessor_version_id, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                activation.activation_id,
                activation.policy_version_id,
                activation.tenant_id,
                activation.environment,
                activation.activation_sequence,
                _iso(activation.activated_at),
                activation.activated_by,
                activation.predecessor_version_id,
                _dump(activation),
            ),
        )
        return activation

    def insert_authority_policy(self, policy: ApprovalAuthorityPolicy) -> None:
        _insert(
            self.connection,
            """
            INSERT INTO approval_authority_policy_versions(
                authority_policy_version_id, authority_policy_id, tenant_id, environment,
                tool_id, operation, resource_kind, resource_id,
                applicable_policy_activation_id, effective_from, effective_until,
                content_hash, created_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                policy.authority_policy_version_id,
                policy.authority_policy_id,
                policy.tenant_id,
                policy.environment,
                policy.operation_scope.tool_id,
                policy.operation_scope.operation,
                policy.resource_scope.kind if policy.resource_scope else None,
                policy.resource_scope.canonical_id if policy.resource_scope else None,
                policy.applicable_policy_activation_id,
                _iso(policy.effective_from),
                _iso(policy.effective_until),
                policy.content_hash,
                _iso(policy.created_at),
                _dump(policy),
            ),
        )

    def list_authority_policies(
        self, tenant_id: str, environment: str
    ) -> list[ApprovalAuthorityPolicy]:
        rows = self.connection.execute(
            """
            SELECT payload_json FROM approval_authority_policy_versions
            WHERE tenant_id = ? AND environment = ? ORDER BY created_at DESC
            """,
            (tenant_id, environment),
        ).fetchall()
        return [_load(ApprovalAuthorityPolicy, row["payload_json"]) for row in rows]


class _AuditEventRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def append(self, event: AuditEventRecord) -> AuditEventRecord:
        previous = self.connection.execute(
            "SELECT durable_sequence, event_hash FROM audit_events WHERE stream_id = ? ORDER BY durable_sequence DESC LIMIT 1",
            (event.stream_id,),
        ).fetchone()
        sequence = self.connection.execute(
            "SELECT COALESCE(MAX(durable_sequence), 0) + 1 AS next_sequence FROM audit_events"
        ).fetchone()["next_sequence"]
        previous_hash = previous["event_hash"] if previous else None
        persisted = event.model_copy(
            update={"durable_sequence": sequence, "previous_event_hash": previous_hash}
        )
        persisted = persisted.model_copy(
            update={
                "event_hash": audit_event_hash(
                    event_id=persisted.event_id,
                    stream_id=persisted.stream_id,
                    event_type=persisted.event_type,
                    actor_principal_id=persisted.actor_principal_id,
                    subject_principal_id=persisted.subject_principal_id,
                    occurred_at=persisted.occurred_at,
                    durable_sequence=sequence,
                    previous_event_hash=previous_hash,
                    payload=persisted.payload,
                )
            }
        )
        _insert(
            self.connection,
            "INSERT INTO audit_events(event_id, stream_id, event_type, actor_principal_id, subject_principal_id, occurred_at, durable_sequence, previous_event_hash, event_hash, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                persisted.event_id,
                persisted.stream_id,
                persisted.event_type,
                persisted.actor_principal_id,
                persisted.subject_principal_id,
                _iso(persisted.occurred_at),
                persisted.durable_sequence,
                persisted.previous_event_hash,
                persisted.event_hash,
                _dump(persisted.payload),
            ),
        )
        return persisted

    def list_stream(self, stream_id: str) -> list[AuditEventRecord]:
        rows = self.connection.execute(
            "SELECT * FROM audit_events WHERE stream_id = ? ORDER BY durable_sequence",
            (stream_id,),
        ).fetchall()
        return [
            AuditEventRecord(
                event_id=row["event_id"],
                stream_id=row["stream_id"],
                event_type=row["event_type"],
                actor_principal_id=row["actor_principal_id"],
                subject_principal_id=row["subject_principal_id"],
                payload=json.loads(row["payload_json"]),
                occurred_at=datetime.fromisoformat(row["occurred_at"]),
                durable_sequence=row["durable_sequence"],
                previous_event_hash=row["previous_event_hash"],
                event_hash=row["event_hash"],
            )
            for row in rows
        ]

    def verify_chain(self) -> AuditVerificationResult:
        rows = self.connection.execute(
            "SELECT * FROM audit_events ORDER BY durable_sequence"
        ).fetchall()
        previous_by_stream: dict[str, str] = {}
        expected_sequence = 1
        for index, row in enumerate(rows):
            sequence = row["durable_sequence"]
            if not isinstance(sequence, int) or sequence != expected_sequence:
                return AuditVerificationResult(
                    valid=False,
                    status="SEQUENCE_GAP",
                    checked_events=index,
                    sequence=sequence if isinstance(sequence, int) else None,
                    detail=f"expected durable sequence {expected_sequence}",
                )
            try:
                payload = json.loads(row["payload_json"])
                event = AuditEventRecord(
                    event_id=row["event_id"],
                    stream_id=row["stream_id"],
                    event_type=row["event_type"],
                    actor_principal_id=row["actor_principal_id"],
                    subject_principal_id=row["subject_principal_id"],
                    payload=payload,
                    occurred_at=datetime.fromisoformat(row["occurred_at"]),
                    durable_sequence=sequence,
                    previous_event_hash=row["previous_event_hash"],
                    event_hash=row["event_hash"],
                )
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                return AuditVerificationResult(
                    valid=False,
                    status="MALFORMED_DATA",
                    checked_events=index,
                    sequence=sequence,
                    detail=str(error),
                )
            if event.event_hash.startswith(AUDIT_EVENT_HASH_FORMAT_PREFIX):
                if not _has_sha256_digest(
                    event.event_hash,
                    f"{AUDIT_EVENT_HASH_FORMAT_PREFIX}sha256:",
                ):
                    return AuditVerificationResult(
                        valid=False,
                        status="MALFORMED_HASH",
                        checked_events=index,
                        sequence=sequence,
                        detail="v2 event hash does not contain a lowercase SHA-256 digest",
                    )
            elif event.event_hash.startswith("sha256:"):
                if not _has_sha256_digest(event.event_hash, "sha256:"):
                    return AuditVerificationResult(
                        valid=False,
                        status="MALFORMED_HASH",
                        checked_events=index,
                        sequence=sequence,
                        detail="legacy event hash does not contain a lowercase SHA-256 digest",
                    )
                if event.event_hash != content_hash(event.payload):
                    return AuditVerificationResult(
                        valid=False,
                        status="EVENT_HASH_MISMATCH",
                        checked_events=index,
                        sequence=sequence,
                        detail="legacy payload does not match event_hash",
                    )
                return AuditVerificationResult(
                    valid=False,
                    status="LEGACY_FORMAT_UNVERIFIED",
                    checked_events=index,
                    sequence=sequence,
                    detail="legacy payload-only hash cannot authenticate event metadata",
                )
            else:
                return AuditVerificationResult(
                    valid=False,
                    status="UNSUPPORTED_FORMAT",
                    checked_events=index,
                    sequence=sequence,
                    detail="event hash format is not supported",
                )
            expected_hash = audit_event_hash(
                event_id=event.event_id,
                stream_id=event.stream_id,
                event_type=event.event_type,
                actor_principal_id=event.actor_principal_id,
                subject_principal_id=event.subject_principal_id,
                occurred_at=event.occurred_at,
                durable_sequence=sequence,
                previous_event_hash=event.previous_event_hash,
                payload=event.payload,
            )
            if event.event_hash != expected_hash:
                return AuditVerificationResult(
                    valid=False,
                    status="EVENT_HASH_MISMATCH",
                    checked_events=index,
                    sequence=sequence,
                    detail="event payload does not match event_hash",
                )
            expected_previous = previous_by_stream.get(event.stream_id)
            if event.previous_event_hash != expected_previous:
                return AuditVerificationResult(
                    valid=False,
                    status="BROKEN_PREVIOUS_LINK",
                    checked_events=index,
                    sequence=sequence,
                    detail="previous_event_hash does not match the preceding event in the stream",
                )
            previous_by_stream[event.stream_id] = event.event_hash
            expected_sequence += 1
        return AuditVerificationResult(
            valid=True,
            status="VALID",
            checked_events=len(rows),
        )
