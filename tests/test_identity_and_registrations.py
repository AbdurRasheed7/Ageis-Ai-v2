from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from aegisai.domain.enums import (
    CredentialStatus,
    CredentialType,
    PrincipalType,
    RegistrationStatus,
    SideEffectClass,
)
from aegisai.domain.registrations import (
    AgentRegistrationVersion,
    RegistrationBinding,
    ToolOperationRegistrationVersion,
)
from aegisai.domain.value_objects import OperationSecurityProfile
from aegisai.identity.models import (
    Credential,
    DelegationGrant,
    DelegationScope,
    Principal,
    credential_can_approve_human_action,
    credential_is_active,
    human_approval_is_eligible,
)


NOW = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)


def principal(principal_type: PrincipalType) -> Principal:
    return Principal(
        principal_id="principal-1",
        principal_type=principal_type,
        tenant_id="tenant-1",
        environment="sandbox",
    )


def credential(credential_type: CredentialType) -> Credential:
    return Credential(
        credential_id="credential-1",
        principal_id="principal-1",
        credential_type=credential_type,
        credential_hash="salted-hash",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=5),
    )


def test_only_human_interactive_credentials_can_satisfy_human_approval() -> None:
    assert credential_can_approve_human_action(
        principal(PrincipalType.HUMAN), credential(CredentialType.HUMAN_INTERACTIVE), NOW
    )
    assert not credential_can_approve_human_action(
        principal(PrincipalType.AGENT), credential(CredentialType.HUMAN_INTERACTIVE), NOW
    )
    assert not credential_can_approve_human_action(
        principal(PrincipalType.HUMAN), credential(CredentialType.AGENT_SERVICE), NOW
    )


def test_revoked_or_expired_credentials_are_not_active() -> None:
    active = credential(CredentialType.HUMAN_INTERACTIVE)
    assert credential_is_active(active, NOW)
    assert not credential_is_active(active.model_copy(update={"status": CredentialStatus.REVOKED}), NOW)
    assert not credential_is_active(
        active.model_copy(update={"expires_at": NOW - timedelta(seconds=1)}), NOW
    )
    assert not credential_is_active(
        active.model_copy(update={"issued_at": NOW + timedelta(seconds=1)}), NOW
    )


def test_credential_scope_and_assurance_are_checked() -> None:
    scoped = credential(CredentialType.HUMAN_INTERACTIVE).model_copy(
        update={"scopes": frozenset({"approve:high-risk"}), "assurance_level": "strong"}
    )
    assert scoped.has_scope("approve:high-risk")
    assert not scoped.has_scope("execute:protected")
    assert credential_can_approve_human_action(
        principal(PrincipalType.HUMAN),
        scoped,
        NOW,
        required_assurance_level="strong",
    )
    assert not credential_can_approve_human_action(
        principal(PrincipalType.HUMAN),
        scoped,
        NOW,
        required_assurance_level="hardware",
    )
    with pytest.raises(ValueError, match="wildcards"):
        Credential(
            credential_id="wildcard",
            principal_id="principal-1",
            credential_type=CredentialType.HUMAN_INTERACTIVE,
            credential_hash="salted-hash",
            scopes=frozenset({"*"}),
            issued_at=NOW,
        )


def test_human_approval_rejects_self_approval_and_unbound_credentials() -> None:
    approver = principal(PrincipalType.HUMAN)
    assert not human_approval_is_eligible(
        approver,
        credential(CredentialType.HUMAN_INTERACTIVE),
        subject_principal_id=approver.principal_id,
        now=NOW,
    )
    assert not human_approval_is_eligible(
        approver,
        credential(CredentialType.HUMAN_INTERACTIVE).model_copy(
            update={"principal_id": "different-principal"}
        ),
        subject_principal_id="subject-1",
        now=NOW,
    )


def test_human_approval_requires_configured_roles_and_scopes() -> None:
    approver = principal(PrincipalType.HUMAN).model_copy(update={"roles": frozenset({"approver"})})
    approver_credential = credential(CredentialType.HUMAN_INTERACTIVE).model_copy(
        update={"scopes": frozenset({"approve:high-risk"})}
    )
    assert human_approval_is_eligible(
        approver,
        approver_credential,
        subject_principal_id="subject-1",
        now=NOW,
        required_roles=frozenset({"approver"}),
        required_scopes=frozenset({"approve:high-risk"}),
    )
    assert not human_approval_is_eligible(
        approver,
        approver_credential,
        subject_principal_id="subject-1",
        now=NOW,
        required_roles=frozenset({"missing-role"}),
        required_scopes=frozenset({"approve:missing"}),
    )


def test_delegation_requires_scope_and_validity() -> None:
    grant = DelegationGrant(
        grant_id="grant-1",
        subject_principal_id="human-1",
        acting_principal_id="service-1",
        scopes=frozenset({"execute:mock-record"}),
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=1),
    )
    assert grant.permits("execute:mock-record", NOW)
    assert not grant.permits("approve:human", NOW)
    assert not grant.model_copy(update={"revoked": True}).permits("execute:mock-record", NOW)
    with pytest.raises(ValueError, match="wildcard"):
        DelegationScope(
            tenant_id="tenant-1",
            environment="sandbox",
            task_id="task-1",
            operation="update",
            resource_kind="record",
            resource_id="record-*",
        )


def make_profile(**updates: object) -> OperationSecurityProfile:
    values: dict[str, object] = {
        "profile_id": "profile-1",
        "side_effect_class": SideEffectClass.IDEMPOTENT_WRITE,
        "supports_conditional_execution": True,
    }
    values.update(updates)
    return OperationSecurityProfile(**values)


def test_non_idempotent_operations_require_reconciliation_and_no_auto_retry() -> None:
    with pytest.raises(ValueError, match="require reconciliation"):
        make_profile(side_effect_class=SideEffectClass.NON_IDEMPOTENT_WRITE)
    with pytest.raises(ValueError, match="cannot allow automatic retry"):
        make_profile(
            side_effect_class=SideEffectClass.NON_IDEMPOTENT_WRITE,
            supports_reconciliation=True,
            allow_automatic_retry=True,
        )


def test_state_mutating_operations_require_conditional_execution() -> None:
    with pytest.raises(ValueError, match="conditional execution support"):
        make_profile(supports_conditional_execution=False)


def test_registration_versions_are_immutable_and_hashable() -> None:
    agent = AgentRegistrationVersion(
        agent_id="agent-1",
        version_id="agent-v1",
        software_reference="test-agent@1",
        status=RegistrationStatus.ACTIVE,
    )
    tool = ToolOperationRegistrationVersion(
        tool_id="mock-record",
        operation="update",
        version_id="tool-v1",
        adapter_id="mock-record-adapter",
        adapter_capability_version="1",
        operation_security_profile=make_profile(),
        side_effect_class=SideEffectClass.IDEMPOTENT_WRITE,
        status=RegistrationStatus.ACTIVE,
    )
    binding = RegistrationBinding(
        agent_registration_version_id=agent.version_id,
        agent_registration_hash=agent.content_hash,
        tool_operation_registration_version_id=tool.version_id,
        tool_operation_registration_hash=tool.content_hash,
        adapter_capability_version=tool.adapter_capability_version,
    )
    changed = tool.model_copy(update={"adapter_capability_version": "2"})
    assert binding.snapshot_hash != RegistrationBinding(
        agent_registration_version_id=agent.version_id,
        agent_registration_hash=agent.content_hash,
        tool_operation_registration_version_id=changed.version_id,
        tool_operation_registration_hash=changed.content_hash,
        adapter_capability_version=changed.adapter_capability_version,
    ).snapshot_hash
    assert binding.matches(agent, tool)
    assert not binding.matches(agent, changed)
    assert not binding.matches(agent.model_copy(update={"status": RegistrationStatus.REVOKED}), tool)
    with pytest.raises(ValueError):
        agent.version_id = "agent-v2"  # type: ignore[misc]
