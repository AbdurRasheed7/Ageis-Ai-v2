from __future__ import annotations

import dataclasses
import re
import sqlite3
import traceback
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

import pytest

from aegisai.application.authentication import (
    AuthenticationInvalid,
    DevelopmentApiKeyResolver,
)
from aegisai.application.contracts import EvaluationRequest
from aegisai.application.evaluation import EvaluationService
from aegisai.application.provisioning import (
    MAX_TTL,
    DevelopmentCredentialIssuer,
    IssuedDevelopmentCredential,
    ProvisioningError,
    ProvisioningRejected,
    ProvisioningUnavailable,
    RejectionReason,
)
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
from aegisai.identity.models import Principal
from aegisai.storage.sqlite import SQLiteDatabase

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc)
SANDBOX = frozenset({"sandbox"})
SCOPES = frozenset({"evaluate:records"})
TTL = timedelta(hours=1)
TOKEN_PATTERN = re.compile(r"aegis_dev_devcred_[0-9a-f]{32}\.[A-Za-z0-9_-]{43}")


class FixedClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def now_utc(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return 100.0


class NoOffset(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str:
        return "no-offset"


def principal(principal_id: str = "agent-1", **updates: Any) -> Principal:
    values: dict[str, Any] = {
        "principal_id": principal_id,
        "principal_type": PrincipalType.AGENT,
        "tenant_id": "tenant-1",
        "environment": "sandbox",
    }
    values.update(updates)
    return Principal(**values)


def make_database(
    path: Path, principals: tuple[Principal, ...] = (), **options: Any
) -> SQLiteDatabase:
    database = SQLiteDatabase(path, **options)
    with database.transaction() as repositories:
        for item in principals or (principal(),):
            repositories.principals.insert(item)
    return database


def issuer(database: Any, **options: Any) -> DevelopmentCredentialIssuer:
    options.setdefault("allowed_environments", SANDBOX)
    options.setdefault("clock", FixedClock())
    return DevelopmentCredentialIssuer(database, **options)


def resolver(database: Any, now: datetime = NOW) -> DevelopmentApiKeyResolver:
    return DevelopmentApiKeyResolver(database, allowed_environments=SANDBOX, clock=FixedClock(now))


def secret_of(issued: IssuedDevelopmentCredential) -> str:
    return issued.token.rpartition(".")[2]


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


def tamper(path: Path, sql: str, parameters: tuple[object, ...]) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(sql, parameters)
        connection.commit()
    finally:
        connection.close()


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "provisioning.sqlite"


@pytest.fixture
def database(path: Path) -> Iterator[SQLiteDatabase]:
    database = make_database(path)
    yield database
    database.close()


# --- Issuance and T02 authentication ---------------------------------------------------


def test_issued_token_authenticates_through_t02_resolver(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    caller = resolver(database).resolve(f"Bearer {issued.token}")
    assert caller.credential_id == issued.credential_id
    assert caller.principal.principal_id == "agent-1"
    assert issued.principal_id == "agent-1"


def test_service_principal_can_be_issued_a_credential(path: Path) -> None:
    database = make_database(path, (principal("service-1", principal_type=PrincipalType.SERVICE),))
    issued = issuer(database).issue("service-1", scopes=SCOPES, ttl=TTL)
    assert (
        resolver(database).resolve(f"Bearer {issued.token}").principal.principal_id == "service-1"
    )
    database.close()


def test_stored_credential_holds_only_the_salted_hash(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    with database.transaction() as repositories:
        stored = repositories.credentials.get(issued.credential_id)
    assert stored is not None
    assert stored.credential_type == CredentialType.AGENT_SERVICE
    assert stored.status == CredentialStatus.ACTIVE
    assert stored.principal_id == "agent-1"
    assert stored.scopes == SCOPES
    assert stored.issued_at == NOW
    assert stored.expires_at == NOW + TTL == issued.expires_at
    assert stored.revoked_at is None
    assert stored.rotated_to_credential_id is None
    assert stored.assurance_level == "basic"
    assert stored.credential_hash.startswith("sha256-salted$v1$")
    assert secret_of(issued) not in stored.credential_hash


def test_token_format_matches_approved_format(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    assert TOKEN_PATTERN.fullmatch(issued.token)
    assert issued.token == f"aegis_dev_{issued.credential_id}.{secret_of(issued)}"
    assert re.fullmatch(r"devcred_[0-9a-f]{32}", issued.credential_id)


def test_each_issuance_is_unique(database: SQLiteDatabase) -> None:
    instance = issuer(database)
    issued = [instance.issue("agent-1", scopes=SCOPES, ttl=TTL) for _ in range(5)]
    assert len({item.credential_id for item in issued}) == 5
    assert len({secret_of(item) for item in issued}) == 5
    with database.transaction() as repositories:
        stored = [repositories.credentials.get(item.credential_id) for item in issued]
    assert all(item is not None for item in stored)
    assert len({item.credential_hash for item in stored if item is not None}) == 5


def test_maximum_ttl_is_accepted(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=MAX_TTL)
    assert MAX_TTL == timedelta(days=30)
    assert issued.expires_at == NOW + timedelta(days=30)


def test_default_clock_is_system_trusted_clock(database: SQLiteDatabase) -> None:
    issued = DevelopmentCredentialIssuer(database, allowed_environments=SANDBOX).issue(
        "agent-1", scopes=SCOPES, ttl=TTL
    )
    current = datetime.now(timezone.utc)
    assert current < issued.expires_at <= current + TTL


# --- Rejections ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stored", "reason"),
    [
        (principal("other"), RejectionReason.PRINCIPAL_NOT_FOUND),
        (principal(active=False), RejectionReason.PRINCIPAL_INACTIVE),
        (
            principal(principal_type=PrincipalType.HUMAN),
            RejectionReason.PRINCIPAL_TYPE_NOT_PERMITTED,
        ),
        (
            principal(principal_type=PrincipalType.ADMINISTRATOR),
            RejectionReason.PRINCIPAL_TYPE_NOT_PERMITTED,
        ),
        (principal(environment="production"), RejectionReason.ENVIRONMENT_NOT_PERMITTED),
        (principal(environment="prod"), RejectionReason.ENVIRONMENT_NOT_PERMITTED),
        (principal(environment="staging"), RejectionReason.ENVIRONMENT_NOT_PERMITTED),
        (principal(environment="Sandbox"), RejectionReason.ENVIRONMENT_NOT_PERMITTED),
    ],
)
def test_ineligible_principals_are_rejected_and_nothing_is_persisted(
    path: Path, stored: Principal, reason: RejectionReason
) -> None:
    database = make_database(path, (stored,))
    before = table_counts(database)
    with pytest.raises(ProvisioningRejected) as raised:
        issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    assert raised.value.reason == reason
    assert str(raised.value) == reason.value
    assert table_counts(database) == before
    database.close()


def test_rejection_messages_are_fixed_per_reason() -> None:
    assert {reason.value for reason in RejectionReason} == {
        "principal not found",
        "principal is inactive",
        "principal type is not permitted for development credentials",
        "principal environment is not permitted for development credentials",
    }
    assert issubclass(ProvisioningRejected, ProvisioningError)
    assert issubclass(ProvisioningUnavailable, ProvisioningError)
    assert not issubclass(ProvisioningRejected, ProvisioningUnavailable)


# --- Configuration and input validation ------------------------------------------------


@pytest.mark.parametrize(
    "allowed",
    [
        frozenset({"production"}),
        frozenset({"prod"}),
        frozenset({"PRODUCTION"}),
        frozenset({"Prod"}),
        frozenset({" production "}),
        frozenset({"sandbox", "prod"}),
    ],
)
def test_production_names_are_rejected_case_insensitively(
    database: SQLiteDatabase, allowed: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match="production"):
        DevelopmentCredentialIssuer(database, allowed_environments=allowed)


@pytest.mark.parametrize(
    "allowed", [frozenset({"staging"}), frozenset({"Sandbox"}), frozenset({"sandbox", "qa"})]
)
def test_unknown_environments_are_rejected_at_configuration(
    database: SQLiteDatabase, allowed: frozenset[str]
) -> None:
    with pytest.raises(ValueError, match="not approved"):
        DevelopmentCredentialIssuer(database, allowed_environments=allowed)


def test_empty_allowlist_is_rejected(database: SQLiteDatabase) -> None:
    with pytest.raises(ValueError, match="empty"):
        DevelopmentCredentialIssuer(database, allowed_environments=frozenset())


@pytest.mark.parametrize("allowed", [{"sandbox"}, ["sandbox"], "sandbox", None, frozenset({1})])
def test_allowlist_must_be_frozenset_of_strings(database: SQLiteDatabase, allowed: Any) -> None:
    with pytest.raises(TypeError):
        DevelopmentCredentialIssuer(database, allowed_environments=allowed)


def test_allowlist_is_required(database: SQLiteDatabase) -> None:
    with pytest.raises(TypeError):
        DevelopmentCredentialIssuer(database)  # type: ignore[call-arg]


class PermissiveFrozenset(frozenset):  # type: ignore[type-arg]
    """Claims to contain every environment."""

    def __contains__(self, item: object) -> bool:
        return True


class SandboxImpostor(str):
    """Equal to everything, hashed like 'production'."""

    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return hash("production")


@pytest.mark.parametrize(
    "allowed",
    [
        PermissiveFrozenset({"sandbox"}),
        PermissiveFrozenset({"production"}),
        PermissiveFrozenset({"staging"}),
        frozenset({SandboxImpostor("sandbox")}),
    ],
)
def test_allowlist_subclasses_are_rejected(database: SQLiteDatabase, allowed: Any) -> None:
    with pytest.raises(TypeError):
        DevelopmentCredentialIssuer(database, allowed_environments=allowed)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_allowlist_subclass_cannot_permit_other_environments(path: Path, environment: str) -> None:
    database = make_database(path, (principal(environment=environment),))
    before = table_counts(database)
    with pytest.raises(TypeError):
        issuer(database, allowed_environments=PermissiveFrozenset({"sandbox"})).issue(
            "agent-1", scopes=SCOPES, ttl=TTL
        )
    with pytest.raises(ProvisioningRejected) as raised:
        issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    assert raised.value.reason == RejectionReason.ENVIRONMENT_NOT_PERMITTED
    assert table_counts(database) == before
    database.close()


class ExplodingDatabase:
    """Any database access fails the test: proves validation precedes I/O."""

    def transaction(self, before_commit: Any = None) -> Any:
        raise AssertionError("database I/O before input validation")

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    ("ttl", "error"),
    [
        (timedelta(0), ValueError),
        (timedelta(seconds=-1), ValueError),
        (MAX_TTL + timedelta(microseconds=1), ValueError),
        (timedelta(days=365), ValueError),
        (3600, TypeError),
        (None, TypeError),
    ],
)
def test_invalid_ttl_is_rejected_before_io(ttl: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        issuer(ExplodingDatabase()).issue("agent-1", scopes=SCOPES, ttl=ttl)


class NeverTooLong(timedelta):
    """Claims never to exceed any maximum."""

    def __gt__(self, other: object) -> bool:
        return False


class PlainSubclass(timedelta):
    pass


@pytest.mark.parametrize(
    "ttl", [NeverTooLong(days=3650), NeverTooLong(days=31), PlainSubclass(hours=1)]
)
def test_ttl_subclasses_are_rejected_before_io(ttl: timedelta) -> None:
    with pytest.raises(TypeError):
        issuer(ExplodingDatabase()).issue("agent-1", scopes=SCOPES, ttl=ttl)


@pytest.mark.parametrize("ttl", [timedelta(microseconds=1), TTL, timedelta(days=29), MAX_TTL])
def test_plain_timedelta_ttls_within_limit_still_work(
    database: SQLiteDatabase, ttl: timedelta
) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=ttl)
    assert issued.expires_at == NOW + ttl
    assert issued.expires_at - NOW <= MAX_TTL


@pytest.mark.parametrize(
    ("scopes", "error"),
    [
        (frozenset(), ValueError),
        (frozenset({""}), ValueError),
        (frozenset({"*"}), ValueError),
        (frozenset({"evaluate:*"}), ValueError),
        (frozenset({"all"}), ValueError),
        ({"evaluate:records"}, TypeError),
        (["evaluate:records"], TypeError),
        (None, TypeError),
        (frozenset({1}), ValueError),
    ],
)
def test_invalid_scopes_are_rejected_before_io(scopes: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        issuer(ExplodingDatabase()).issue("agent-1", scopes=scopes, ttl=TTL)


@pytest.mark.parametrize("principal_id", ["", None, 7])
def test_invalid_principal_id_is_rejected_before_io(principal_id: Any) -> None:
    with pytest.raises(ValueError):
        issuer(ExplodingDatabase()).issue(principal_id, scopes=SCOPES, ttl=TTL)


@pytest.mark.parametrize(
    "now", [datetime(2026, 10, 25, 12, 0), datetime(2026, 10, 25, 12, 0, tzinfo=NoOffset())]
)
def test_untrusted_clock_is_unavailable_before_io(now: datetime) -> None:
    with pytest.raises(ProvisioningUnavailable):
        issuer(ExplodingDatabase(), clock=FixedClock(now)).issue("agent-1", scopes=SCOPES, ttl=TTL)


# --- Storage failures ------------------------------------------------------------------


def test_closed_database_is_unavailable(database: SQLiteDatabase) -> None:
    instance = issuer(database)
    database.close()
    with pytest.raises(ProvisioningUnavailable):
        instance.issue("agent-1", scopes=SCOPES, ttl=TTL)


def test_commit_failure_returns_no_token_and_persists_nothing(path: Path) -> None:
    database = make_database(path)
    before = table_counts(database)

    def failing_hook() -> None:
        raise RuntimeError("injected storage failure")

    database.before_commit = failing_hook
    result: list[IssuedDevelopmentCredential] = []
    with pytest.raises(ProvisioningUnavailable):
        result.append(issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL))
    assert result == []
    database.before_commit = None
    assert table_counts(database) == before
    database.close()


def test_corrupt_principal_record_is_unavailable(path: Path) -> None:
    database = make_database(path)
    tamper(
        path, "UPDATE principals SET payload_json = ? WHERE principal_id = ?", ("{bad", "agent-1")
    )
    before = table_counts(database)
    with pytest.raises(ProvisioningUnavailable):
        issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    assert table_counts(database) == before
    database.close()


@pytest.mark.parametrize(
    "updates",
    [
        {},
        {"active": False},
        {"principal_type": PrincipalType.HUMAN},
        {"principal_type": PrincipalType.ADMINISTRATOR},
        {"environment": "production"},
        {"active": False, "principal_type": PrincipalType.HUMAN, "environment": "staging"},
    ],
)
def test_principal_payload_id_mismatch_is_unavailable(path: Path, updates: dict[str, Any]) -> None:
    database = make_database(path)
    swapped = principal("agent-other", **updates).model_dump_json(exclude={"row_version"})
    tamper(
        path, "UPDATE principals SET payload_json = ? WHERE principal_id = ?", (swapped, "agent-1")
    )
    before = table_counts(database)
    with pytest.raises(ProvisioningUnavailable):
        issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    assert table_counts(database) == before
    database.close()


def test_issue_inside_open_transaction_fails_closed(database: SQLiteDatabase) -> None:
    instance = issuer(database)
    with database.transaction():
        with pytest.raises(ProvisioningUnavailable):
            instance.issue("agent-1", scopes=SCOPES, ttl=TTL)
    with database.transaction() as repositories:
        assert repositories.credentials.list_for_principal("agent-1") == []


# --- Secret exposure -------------------------------------------------------------------


def test_token_is_excluded_from_repr_and_result_is_frozen(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    for rendered in (repr(issued), str(issued)):
        assert issued.token not in rendered
        assert secret_of(issued) not in rendered
        assert "token" not in rendered
    assert issued.credential_id in repr(issued)
    with pytest.raises(dataclasses.FrozenInstanceError):
        issued.token = "other"  # type: ignore[misc]


def test_plaintext_secret_is_never_persisted(path: Path) -> None:
    database = make_database(path)
    issued = [issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL) for _ in range(3)]
    database.close()
    stored = b"".join(
        candidate.read_bytes()
        for candidate in path.parent.iterdir()
        if candidate.name.startswith(path.name)
    )
    for item in issued:
        assert secret_of(item).encode() not in stored
        assert item.token.encode() not in stored
        assert item.credential_id.encode() in stored


def test_errors_carry_no_secrets_and_nothing_is_logged(
    path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    database = make_database(
        path, (principal(), principal("human-1", principal_type=PrincipalType.HUMAN))
    )
    instance = issuer(database)
    issued = instance.issue("agent-1", scopes=SCOPES, ttl=TTL)
    errors: list[ProvisioningError] = []
    with pytest.raises(ProvisioningRejected) as rejected:
        instance.issue("human-1", scopes=SCOPES, ttl=TTL)
    errors.append(rejected.value)
    database.close()
    with pytest.raises(ProvisioningUnavailable) as unavailable:
        instance.issue("agent-1", scopes=SCOPES, ttl=TTL)
    errors.append(unavailable.value)
    for error in errors:
        rendered = "".join(traceback.format_exception(error)) + repr(error) + str(error)
        assert secret_of(issued) not in rendered
        assert "sha256-salted" not in rendered
        assert error.__cause__ is None
        assert error.__suppress_context__ or error.__context__ is None
    assert caplog.records == []


def test_issuance_persists_no_audit_events(database: SQLiteDatabase) -> None:
    before = table_counts(database)
    issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    after = table_counts(database)
    assert after["audit_events"] == before["audit_events"] == 0
    assert after["credentials"] == before["credentials"] + 1
    assert {name: count for name, count in after.items() if name != "credentials"} == {
        name: count for name, count in before.items() if name != "credentials"
    }


# --- Lifecycle with T02 ----------------------------------------------------------------


def test_issued_credential_expires_at_ttl(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    header = f"Bearer {issued.token}"
    assert resolver(database, NOW + TTL - timedelta(microseconds=1)).resolve(header)
    with pytest.raises(AuthenticationInvalid):
        resolver(database, NOW + TTL).resolve(header)


def test_revoked_issued_credential_no_longer_authenticates(database: SQLiteDatabase) -> None:
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    with database.transaction() as repositories:
        stored = repositories.credentials.get(issued.credential_id)
        assert stored is not None
        repositories.credentials.compare_and_set(
            stored.model_copy(update={"status": CredentialStatus.REVOKED}),
            expected_version=stored.row_version,
        )
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(f"Bearer {issued.token}")


def test_wrong_secret_for_issued_credential_does_not_authenticate(
    database: SQLiteDatabase,
) -> None:
    first = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    second = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    with pytest.raises(AuthenticationInvalid):
        resolver(database).resolve(f"Bearer aegis_dev_{first.credential_id}.{secret_of(second)}")


# --- Integration with EvaluationService ------------------------------------------------


def seed_evaluation(database: SQLiteDatabase) -> None:
    profile = OperationSecurityProfile(
        profile_id="profile-v1",
        side_effect_class=SideEffectClass.IDEMPOTENT_WRITE,
        supports_conditional_execution=True,
        required_scopes=SCOPES,
    )
    scope = PolicyScope(
        tenant_id="tenant-1",
        environment="sandbox",
        tool_id="records",
        operation="update",
        resource_kind="record",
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
                scope=scope,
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
                tenant_id="tenant-1",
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


def test_issued_credential_drives_evaluation(database: SQLiteDatabase) -> None:
    seed_evaluation(database)
    issued = issuer(database).issue("agent-1", scopes=SCOPES, ttl=TTL)
    caller = resolver(database).resolve(f"Bearer {issued.token}")
    request = EvaluationRequest(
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
    result = EvaluationService(database, clock=FixedClock()).evaluate(request)
    assert result.outcome == DecisionOutcome.ALLOW
