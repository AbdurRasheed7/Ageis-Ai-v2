from __future__ import annotations

import sqlite3
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import aegisai.application.authentication as authentication
from aegisai.application.authentication import (
    PERMITTED_DEVELOPMENT_ENVIRONMENTS,
    AuthenticatedCaller,
    AuthenticationError,
    AuthenticationInvalid,
    AuthenticationRequired,
    AuthenticationUnavailable,
    DevelopmentApiKeyResolver,
    PrincipalResolver,
)
from aegisai.application.contracts import EvaluationRequest
from aegisai.application.evaluation import EvaluationService
from aegisai.domain.entities import TaskRecord
from aegisai.domain.enums import (
    CredentialStatus,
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
from aegisai.identity.models import Credential, Principal
from aegisai.identity.secrets import generate_secret, hash_secret
from aegisai.storage.errors import PersistenceError
from aegisai.storage.sqlite import SQLiteDatabase

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
SANDBOX = frozenset({"sandbox"})


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def now_utc(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return 100.0


class Keys:
    """Real T01 secrets issued for a test database."""

    def __init__(self) -> None:
        self.secrets: dict[str, str] = {}
        self.hashes: dict[str, str] = {}

    def issue(self, credential_id: str) -> str:
        secret = generate_secret()
        self.secrets[credential_id] = secret
        self.hashes[credential_id] = hash_secret(secret)
        return self.hashes[credential_id]

    def header(self, credential_id: str, secret: str | None = None) -> str:
        return f"Bearer aegis_dev_{credential_id}.{secret or self.secrets[credential_id]}"


def principal(principal_id: str = "agent-1", **updates: Any) -> Principal:
    values: dict[str, Any] = {
        "principal_id": principal_id,
        "principal_type": PrincipalType.AGENT,
        "tenant_id": "tenant-1",
        "environment": "sandbox",
    }
    values.update(updates)
    return Principal(**values)


def credential(keys: Keys, credential_id: str = "key-1", **updates: Any) -> Credential:
    values: dict[str, Any] = {
        "credential_id": credential_id,
        "principal_id": "agent-1",
        "credential_type": CredentialType.AGENT_SERVICE,
        "credential_hash": keys.issue(credential_id),
        "scopes": frozenset({"evaluate:records"}),
        "issued_at": NOW - timedelta(minutes=1),
        "expires_at": NOW + timedelta(minutes=10),
    }
    values.update(updates)
    return Credential(**values)


def make_database(
    path: Path,
    keys: Keys,
    *,
    principals: tuple[Principal, ...] | None = None,
    credentials: tuple[Credential, ...] | None = None,
    **database_options: Any,
) -> SQLiteDatabase:
    database = SQLiteDatabase(path, **database_options)
    with database.transaction() as repositories:
        for item in principals if principals is not None else (principal(),):
            repositories.principals.insert(item)
        for item in credentials if credentials is not None else (credential(keys),):
            repositories.credentials.insert(item)
    return database


def tamper(path: Path, sql: str, parameters: tuple[object, ...]) -> None:
    """Edit stored rows through a separate raw connection (foreign keys off)."""
    connection = sqlite3.connect(path)
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


def resolver(database: SQLiteDatabase, **options: Any) -> DevelopmentApiKeyResolver:
    options.setdefault("allowed_environments", SANDBOX)
    options.setdefault("clock", FixedClock())
    return DevelopmentApiKeyResolver(database, **options)


def table_counts(database: SQLiteDatabase) -> dict[str, int]:
    with database.transaction() as repositories:
        names = [
            row["name"]
            for row in repositories.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        ]
        return {
            name: repositories.connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            for name in names
        }


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
def database(tmp_path: Path, keys: Keys) -> Iterator[SQLiteDatabase]:
    database = make_database(tmp_path / "auth.sqlite", keys)
    yield database
    database.close()


# --- Successful resolution -------------------------------------------------------------


def test_valid_agent_service_key_resolves_caller_from_stored_records(
    database: SQLiteDatabase, keys: Keys
) -> None:
    caller = resolver(database).resolve(keys.header("key-1"))
    assert isinstance(caller, AuthenticatedCaller)
    assert caller.credential_id == "key-1"
    with database.transaction() as repositories:
        stored = repositories.principals.get("agent-1")
    assert caller.principal == stored
    assert caller.principal.tenant_id == "tenant-1"
    assert caller.principal.environment == "sandbox"


def test_resolver_satisfies_protocol_and_caller_is_immutable(
    database: SQLiteDatabase, keys: Keys
) -> None:
    instance: PrincipalResolver = resolver(database)
    caller = instance.resolve(keys.header("key-1"))
    with pytest.raises(ValidationError, match="frozen"):
        caller.credential_id = "other"  # type: ignore[misc]
    assert set(AuthenticatedCaller.model_fields) == {"principal", "credential_id"}


def test_credential_id_at_maximum_length_is_accepted(tmp_path: Path, keys: Keys) -> None:
    long_id = "a" * 128
    database = make_database(
        tmp_path / "long.sqlite", keys, credentials=(credential(keys, long_id),)
    )
    assert resolver(database).resolve(keys.header(long_id)).credential_id == long_id
    database.close()


def test_default_clock_is_system_trusted_clock(database: SQLiteDatabase, keys: Keys) -> None:
    # Credential validity is relative to NOW; issue one valid for the real current time.
    current = datetime.now(timezone.utc)
    with database.transaction() as repositories:
        repositories.credentials.insert(
            credential(keys, "key-now", issued_at=current - timedelta(minutes=1), expires_at=None)
        )
    caller = DevelopmentApiKeyResolver(database, allowed_environments=SANDBOX).resolve(
        keys.header("key-now")
    )
    assert caller.credential_id == "key-now"


# --- Missing and malformed headers -----------------------------------------------------


@pytest.mark.parametrize("header", [None, ""])
def test_missing_header_requires_authentication(
    database: SQLiteDatabase, header: str | None
) -> None:
    with pytest.raises(AuthenticationRequired):
        resolver(database).resolve(header)


def malformed_headers(keys: Keys) -> list[str]:
    secret = keys.secrets["key-1"]
    return [
        " ",
        "Bearer",
        "Bearer ",
        f"bearer aegis_dev_key-1.{secret}",
        f"BEARER aegis_dev_key-1.{secret}",
        f"Bearer  aegis_dev_key-1.{secret}",
        f"Bearer\taegis_dev_key-1.{secret}",
        f" Bearer aegis_dev_key-1.{secret}",
        f"Bearer aegis_dev_key-1.{secret} ",
        f"Bearer aegis_dev_key-1.{secret}\n",
        f"Basic aegis_dev_key-1.{secret}",
        f"Bearer aegis_live_key-1.{secret}",
        f"Bearer AEGIS_DEV_key-1.{secret}",
        f"Bearer key-1.{secret}",
        f"Bearer aegis_dev_.{secret}",
        "Bearer aegis_dev_key-1",
        "Bearer aegis_dev_key-1.",
        f"Bearer aegis_dev_key-1..{secret}",
        f"Bearer aegis_dev_key-1.{secret}.extra",
        f"Bearer aegis_dev_key.1.{secret}",
        f"Bearer aegis_dev_key!1.{secret}",
        f"Bearer aegis_dev_key 1.{secret}",
        f"Bearer aegis_dev_kéy-1.{secret}",
        f"Bearer aegis_dev_{'a' * 129}.{secret}",
        f"Bearer aegis_dev_key-1.{secret}=",
        f"Bearer aegis_dev_key-1.{secret[:-1]}",
        f"Bearer aegis_dev_key-1.{secret}{'A' * 512}",
    ]


def test_malformed_headers_are_uniformly_invalid(database: SQLiteDatabase, keys: Keys) -> None:
    instance = resolver(database)
    headers = malformed_headers(keys)
    assert len(f"Bearer aegis_dev_key-1.{keys.secrets['key-1']}{'A' * 512}") > 512
    for header in headers:
        with pytest.raises(AuthenticationInvalid) as raised:
            instance.resolve(header)
        assert str(raised.value) == "invalid credentials"


# --- Secret and credential checks ------------------------------------------------------


def test_credential_id_alone_or_with_wrong_secret_never_authenticates(
    tmp_path: Path, keys: Keys
) -> None:
    database = make_database(
        tmp_path / "secret.sqlite",
        keys,
        credentials=(credential(keys, "key-1"), credential(keys, "key-2")),
    )
    instance = resolver(database)
    for header in (
        "Bearer aegis_dev_key-1",
        keys.header("key-1", generate_secret()),
        keys.header("key-1", keys.secrets["key-2"]),
        keys.header("key-1", "A" * 43),
    ):
        with pytest.raises(AuthenticationInvalid):
            instance.resolve(header)
    assert instance.resolve(keys.header("key-2")).credential_id == "key-2"
    database.close()


def test_unknown_credential_id_is_invalid_and_uses_dummy_hash(
    database: SQLiteDatabase, keys: Keys, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    real_verify = authentication.verify_secret

    def recording_verify(secret: str, stored_hash: str) -> bool:
        seen.append(stored_hash)
        return real_verify(secret, stored_hash)

    monkeypatch.setattr(authentication, "verify_secret", recording_verify)
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("unknown-key", keys.secrets["key-1"]))
    assert seen == [authentication._DUMMY_HASH]
    assert seen[0].startswith("sha256-salted$v1$")


def test_credential_id_lookup_is_case_sensitive(database: SQLiteDatabase, keys: Keys) -> None:
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("KEY-1", keys.secrets["key-1"]))


@pytest.mark.parametrize(
    "credential_type",
    [
        CredentialType.HUMAN_INTERACTIVE,
        CredentialType.EXECUTION_SERVICE,
        CredentialType.ADMINISTRATIVE,
        CredentialType.TEST_ONLY,
    ],
)
def test_only_agent_service_credentials_are_accepted(
    tmp_path: Path, keys: Keys, credential_type: CredentialType
) -> None:
    database = make_database(
        tmp_path / "type.sqlite",
        keys,
        credentials=(credential(keys, credential_type=credential_type),),
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


@pytest.mark.parametrize(
    "updates",
    [
        {"status": CredentialStatus.REVOKED},
        {"status": CredentialStatus.EXPIRED},
        {"status": CredentialStatus.ROTATED},
        {"issued_at": NOW + timedelta(seconds=1)},
        {"expires_at": NOW},
        {"revoked_at": NOW},
        {"revoked_at": NOW - timedelta(seconds=1)},
    ],
)
def test_inactive_credentials_are_invalid(
    tmp_path: Path, keys: Keys, updates: dict[str, Any]
) -> None:
    database = make_database(
        tmp_path / "inactive.sqlite", keys, credentials=(credential(keys, **updates),)
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


# --- Principal checks ------------------------------------------------------------------


def test_missing_principal_is_invalid(tmp_path: Path, keys: Keys) -> None:
    path = tmp_path / "missing-principal.sqlite"
    database = make_database(path, keys)
    tamper(path, "DELETE FROM principals WHERE principal_id = ?", ("agent-1",))
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


def test_inactive_principal_is_invalid(tmp_path: Path, keys: Keys) -> None:
    database = make_database(
        tmp_path / "inactive-principal.sqlite", keys, principals=(principal(active=False),)
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


def test_principal_relationship_mismatch_is_invalid(tmp_path: Path, keys: Keys) -> None:
    path = tmp_path / "mismatch.sqlite"
    database = make_database(path, keys)
    swapped = principal("agent-other").model_dump_json(exclude={"row_version"})
    tamper(
        path, "UPDATE principals SET payload_json = ? WHERE principal_id = ?", (swapped, "agent-1")
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


def test_credential_payload_id_mismatch_is_invalid(tmp_path: Path, keys: Keys) -> None:
    path = tmp_path / "credential-mismatch.sqlite"
    database = make_database(path, keys)
    with database.transaction() as repositories:
        stored = repositories.credentials.get("key-1")
    assert stored is not None
    swapped = stored.model_copy(update={"credential_id": "key-other"})
    tamper(
        path,
        "UPDATE credentials SET payload_json = ? WHERE credential_id = ?",
        (swapped.model_dump_json(exclude={"row_version"}), "key-1"),
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


# --- Environment allowlist -------------------------------------------------------------


def test_only_sandbox_is_permitted_initially() -> None:
    assert PERMITTED_DEVELOPMENT_ENVIRONMENTS == frozenset({"sandbox"})


@pytest.mark.parametrize(
    "environment", ["production", "prod", "Sandbox", "SANDBOX", "staging", "dev"]
)
def test_principal_outside_allowlist_is_invalid(
    tmp_path: Path, keys: Keys, environment: str
) -> None:
    database = make_database(
        tmp_path / "environment.sqlite", keys, principals=(principal(environment=environment),)
    )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


@pytest.mark.parametrize(
    "allowed",
    [
        frozenset({"production"}),
        frozenset({"prod"}),
        frozenset({"PRODUCTION"}),
        frozenset({"Prod"}),
        frozenset({" production "}),
        frozenset({"sandbox", "prod"}),
        frozenset({"sandbox", "Production"}),
    ],
)
def test_production_names_are_rejected_case_insensitively(
    database: SQLiteDatabase, allowed: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match="production"):
        DevelopmentApiKeyResolver(database, allowed_environments=allowed)


@pytest.mark.parametrize(
    "allowed",
    [
        frozenset({"staging"}),
        frozenset({"dev"}),
        frozenset({"Sandbox"}),
        frozenset({"sandbox", "qa"}),
    ],
)
def test_unknown_environments_are_rejected_at_configuration(
    database: SQLiteDatabase, allowed: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match="not approved"):
        DevelopmentApiKeyResolver(database, allowed_environments=allowed)


def test_empty_allowlist_is_rejected(database: SQLiteDatabase) -> None:
    with pytest.raises(ValueError, match="empty"):
        DevelopmentApiKeyResolver(database, allowed_environments=frozenset())


@pytest.mark.parametrize("allowed", [{"sandbox"}, ["sandbox"], "sandbox", None, frozenset({1})])
def test_allowlist_must_be_frozenset_of_strings(database: SQLiteDatabase, allowed: Any) -> None:
    with pytest.raises(TypeError):
        DevelopmentApiKeyResolver(database, allowed_environments=allowed)


def test_allowlist_is_required(database: SQLiteDatabase) -> None:
    with pytest.raises(TypeError):
        DevelopmentApiKeyResolver(database)  # type: ignore[call-arg]


# --- Storage failures and corrupt records ----------------------------------------------


def test_closed_database_is_unavailable(database: SQLiteDatabase, keys: Keys) -> None:
    instance = resolver(database)
    database.close()
    with pytest.raises(AuthenticationUnavailable):
        instance.resolve(keys.header("key-1"))


def test_commit_hook_failure_is_unavailable(tmp_path: Path, keys: Keys) -> None:
    database = make_database(tmp_path / "hook.sqlite", keys)

    def failing_hook() -> None:
        raise RuntimeError("injected storage failure")

    database.before_commit = failing_hook
    with pytest.raises(AuthenticationUnavailable):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


@pytest.mark.parametrize(
    "table,key_column,key",
    [("credentials", "credential_id", "key-1"), ("principals", "principal_id", "agent-1")],
)
def test_corrupt_records_are_unavailable_not_invalid(
    tmp_path: Path, keys: Keys, table: str, key_column: str, key: str
) -> None:
    path = tmp_path / "corrupt.sqlite"
    database = make_database(path, keys)
    tamper(path, f"UPDATE {table} SET payload_json = ? WHERE {key_column} = ?", ("{not json", key))
    with pytest.raises(AuthenticationUnavailable):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


def test_naive_stored_timestamp_is_unavailable(tmp_path: Path, keys: Keys) -> None:
    path = tmp_path / "naive.sqlite"
    database = make_database(path, keys)
    with database.transaction() as repositories:
        stored = repositories.credentials.get("key-1")
    assert stored is not None
    naive = stored.model_copy(update={"issued_at": datetime(2026, 10, 25, 11, 0)})
    tamper(
        path,
        "UPDATE credentials SET payload_json = ? WHERE credential_id = ?",
        (naive.model_dump_json(exclude={"row_version"}), "key-1"),
    )
    with pytest.raises(AuthenticationUnavailable):
        resolver(database).resolve(keys.header("key-1"))
    database.close()


def test_naive_clock_is_unavailable(database: SQLiteDatabase, keys: Keys) -> None:
    instance = resolver(database, clock=FixedClock(datetime(2026, 10, 25, 12, 0)))
    with pytest.raises(AuthenticationUnavailable):
        instance.resolve(keys.header("key-1"))


# --- Uniformity and leakage ------------------------------------------------------------


def failing_cases(tmp_path: Path) -> tuple[Keys, list[tuple[str, AuthenticationError]]]:
    """Run every failure class; return the issued keys and (header, exception) pairs."""
    keys = Keys()
    database = make_database(
        tmp_path / "leak.sqlite",
        keys,
        principals=(
            principal(),
            principal("agent-prod", environment="production"),
            principal("agent-off", active=False),
        ),
        credentials=(
            credential(keys, "key-1"),
            credential(keys, "key-human", credential_type=CredentialType.HUMAN_INTERACTIVE),
            credential(keys, "key-revoked", status=CredentialStatus.REVOKED),
            credential(keys, "key-prod", principal_id="agent-prod"),
            credential(keys, "key-off", principal_id="agent-off"),
        ),
    )
    instance = resolver(database)
    headers = [
        keys.header("key-1", generate_secret()),
        keys.header("unknown", keys.secrets["key-1"]),
        keys.header("key-human"),
        keys.header("key-revoked"),
        keys.header("key-prod"),
        keys.header("key-off"),
        f"bearer aegis_dev_key-1.{keys.secrets['key-1']}",
    ]
    results: list[tuple[str, AuthenticationError]] = []
    for header in headers:
        with pytest.raises(AuthenticationError) as raised:
            instance.resolve(header)
        results.append((header, raised.value))
    database.close()
    with pytest.raises(AuthenticationUnavailable) as unavailable:
        instance.resolve(keys.header("key-1"))
    results.append((keys.header("key-1"), unavailable.value))
    return keys, results


def test_invalid_failures_are_indistinguishable(tmp_path: Path) -> None:
    _, results = failing_cases(tmp_path)
    errors = [error for _, error in results[:-1]]
    assert len(errors) == 7
    assert {type(error) for error in errors} == {AuthenticationInvalid}
    assert {str(error) for error in errors} == {"invalid credentials"}
    assert {error.args for error in errors} == {("invalid credentials",)}
    assert all(not vars(error) for error in errors)


def test_no_secret_token_hash_or_header_leaks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    keys, results = failing_cases(tmp_path)
    sensitive = [*keys.secrets.values(), *keys.hashes.values(), *(header for header, _ in results)]
    for _, error in results:
        rendered = "".join(traceback.format_exception(error)) + repr(error) + str(error)
        for value in sensitive:
            assert value not in rendered
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None
    assert caplog.records == []


def test_caller_exposes_no_secret_or_hash(database: SQLiteDatabase, keys: Keys) -> None:
    caller = resolver(database).resolve(keys.header("key-1"))
    rendered = repr(caller) + str(caller) + caller.model_dump_json() + str(caller.model_dump())
    assert keys.secrets["key-1"] not in rendered
    assert keys.hashes["key-1"] not in rendered
    assert "credential_hash" not in rendered


# --- Read-only behaviour and transaction ordering --------------------------------------


def test_resolution_writes_nothing_and_persists_no_audit_events(
    database: SQLiteDatabase, keys: Keys
) -> None:
    before = table_counts(database)
    with database.transaction() as repositories:
        stored_before = repositories.credentials.get("key-1")
    instance = resolver(database)
    instance.resolve(keys.header("key-1"))
    for header in (
        keys.header("key-1", generate_secret()),
        keys.header("nope", generate_secret()),
        "Bearer x",
    ):
        with pytest.raises(AuthenticationInvalid):
            instance.resolve(header)
    assert table_counts(database) == before
    assert before["audit_events"] == 0
    with database.transaction() as repositories:
        assert repositories.credentials.get("key-1") == stored_before


class RecordingDatabase:
    """Wraps a database and records when each transaction opens and closes."""

    def __init__(self, inner: SQLiteDatabase, events: list[str], label: list[str]) -> None:
        self.inner = inner
        self.events = events
        self.label = label

    @contextmanager
    def transaction(self, before_commit: Any = None) -> Iterator[Any]:
        name = self.label[0]
        self.events.append(f"{name}:open")
        try:
            with self.inner.transaction(before_commit=before_commit) as repositories:
                yield repositories
        finally:
            self.events.append(f"{name}:closed")

    def close(self) -> None:
        self.inner.close()


def test_resolve_transaction_closes_before_evaluation_opens(tmp_path: Path) -> None:
    keys = Keys()
    inner = seed_evaluation_database(tmp_path / "order.sqlite", keys)
    events: list[str] = []
    label = ["resolve"]
    recording = RecordingDatabase(inner, events, label)
    caller = DevelopmentApiKeyResolver(
        recording, allowed_environments=SANDBOX, clock=FixedClock()
    ).resolve(keys.header("key-1"))
    label[0] = "evaluate"
    result = EvaluationService(recording, clock=FixedClock()).evaluate(evaluation_request(caller))
    assert events[:3] == ["resolve:open", "resolve:closed", "evaluate:open"]
    assert result.outcome == DecisionOutcome.ALLOW
    inner.close()


def test_resolve_inside_open_transaction_fails_closed(database: SQLiteDatabase, keys: Keys) -> None:
    instance = resolver(database)
    with database.transaction():
        with pytest.raises(AuthenticationUnavailable):
            instance.resolve(keys.header("key-1"))


# --- Integration with EvaluationService ------------------------------------------------


def seed_evaluation_database(
    path: Path, keys: Keys, *, task_tenant: str = "tenant-1"
) -> SQLiteDatabase:
    database = make_database(path, keys)
    profile = OperationSecurityProfile(
        profile_id="profile-v1",
        side_effect_class=SideEffectClass.IDEMPOTENT_WRITE,
        supports_conditional_execution=True,
        required_scopes=frozenset({"evaluate:records"}),
    )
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
    policy = PolicyVersion(
        policy_id=document.policy_id,
        version_id=document.version_id,
        tenant_id=document.tenant_id,
        environment=document.environment,
        content_hash=content_hash(document),
        document=document,
        created_at=NOW,
        created_by="admin-1",
    )
    with database.transaction() as repositories:
        repositories.tasks.insert(
            TaskRecord(
                task_id="task-1",
                subject_principal_id="agent-1",
                session_id="session-1",
                agent_registration_version_id="agent-v1",
                original_request="Update the record",
                objective="Update the record",
                tenant_id=task_tenant,
                environment="sandbox",
                created_at=NOW - timedelta(minutes=1),
                expires_at=NOW + timedelta(minutes=10),
            )
        )
        repositories.registrations.insert_agent(
            AgentRegistrationVersion(
                agent_id="agent-1",
                version_id="agent-v1",
                software_reference="test-agent@1",
                tool_operation_version_ids=frozenset({"tool-v1"}),
                status=RegistrationStatus.ACTIVE,
                effective_from=NOW - timedelta(minutes=1),
            )
        )
        repositories.registrations.insert_tool(
            ToolOperationRegistrationVersion(
                tool_id="records",
                operation="update",
                version_id="tool-v1",
                adapter_id="mock-records",
                adapter_capability_version="1",
                operation_security_profile=profile,
                side_effect_class=SideEffectClass.IDEMPOTENT_WRITE,
                status=RegistrationStatus.ACTIVE,
                effective_from=NOW - timedelta(minutes=1),
            )
        )
        repositories.policies.insert_version(policy)
        repositories.policies.activate(
            activation_id="activation-1",
            policy_version_id=policy.version_id,
            tenant_id=policy.tenant_id,
            environment=policy.environment,
            activated_at=NOW,
            activated_by="admin-1",
        )
    return database


def evaluation_request(caller: AuthenticatedCaller) -> EvaluationRequest:
    return EvaluationRequest(
        request_id="request-1",
        credential_id=caller.credential_id,
        idempotency_key="key-1",
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="tool-v1",
        operation="update",
        resource=ResourceIdentity(kind="record", canonical_id="record-1"),
        arguments={"value": "safe"},
        resource_preconditions=(ResourcePrecondition(kind="VERSION", expected_value="3"),),
        declared_intent="Update the record",
    )


def test_resolved_caller_drives_evaluation(tmp_path: Path) -> None:
    keys = Keys()
    database = seed_evaluation_database(tmp_path / "integration.sqlite", keys)
    caller = resolver(database).resolve(keys.header("key-1"))
    result = EvaluationService(database, clock=FixedClock()).evaluate(evaluation_request(caller))
    assert result.outcome == DecisionOutcome.ALLOW
    database.close()


def test_cross_tenant_task_is_denied_by_evaluation(tmp_path: Path) -> None:
    keys = Keys()
    database = seed_evaluation_database(tmp_path / "tenant.sqlite", keys, task_tenant="tenant-2")
    caller = resolver(database).resolve(keys.header("key-1"))
    assert caller.principal.tenant_id == "tenant-1"
    result = EvaluationService(database, clock=FixedClock()).evaluate(evaluation_request(caller))
    assert result.outcome == DecisionOutcome.DENY
    assert result.disposition == "TENANT_OR_ENVIRONMENT_MISMATCH"
    database.close()


def test_revocation_after_resolution_is_caught_by_evaluation(tmp_path: Path) -> None:
    keys = Keys()
    database = seed_evaluation_database(tmp_path / "revoked.sqlite", keys)
    caller = resolver(database).resolve(keys.header("key-1"))
    with database.transaction() as repositories:
        stored = repositories.credentials.get("key-1")
        assert stored is not None
        repositories.credentials.compare_and_set(
            stored.model_copy(update={"status": CredentialStatus.REVOKED}),
            expected_version=stored.row_version,
        )
    result = EvaluationService(database, clock=FixedClock()).evaluate(evaluation_request(caller))
    assert result.outcome == DecisionOutcome.DENY
    database.close()


def test_persistence_error_is_not_an_authentication_error() -> None:
    assert not issubclass(AuthenticationUnavailable, PersistenceError)
    assert issubclass(AuthenticationUnavailable, AuthenticationError)
