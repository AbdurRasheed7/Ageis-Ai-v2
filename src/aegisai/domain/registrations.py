from __future__ import annotations

from datetime import datetime

from pydantic import Field

from .enums import RegistrationStatus, SideEffectClass
from .fingerprints import content_hash
from .value_objects import DomainModel, OperationSecurityProfile


class AgentRegistrationVersion(DomainModel):
    agent_id: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    software_reference: str = Field(min_length=1)
    capabilities: frozenset[str] = frozenset()
    tool_operation_version_ids: frozenset[str] = frozenset()
    status: RegistrationStatus = RegistrationStatus.CANDIDATE
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    row_version: int = Field(default=0, ge=0)

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ToolOperationRegistrationVersion(DomainModel):
    tool_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    version_id: str = Field(min_length=1)
    argument_schema_version: int = Field(default=1, ge=1)
    resource_schema_version: int = Field(default=1, ge=1)
    adapter_id: str = Field(min_length=1)
    adapter_capability_version: str = Field(min_length=1)
    operation_security_profile: OperationSecurityProfile
    side_effect_class: SideEffectClass
    status: RegistrationStatus = RegistrationStatus.CANDIDATE
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    row_version: int = Field(default=0, ge=0)

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RegistrationBinding(DomainModel):
    agent_registration_version_id: str = Field(min_length=1)
    agent_registration_hash: str = Field(min_length=1)
    tool_operation_registration_version_id: str = Field(min_length=1)
    tool_operation_registration_hash: str = Field(min_length=1)
    adapter_capability_version: str = Field(min_length=1)

    @property
    def snapshot_hash(self) -> str:
        return content_hash(self)

    def matches(
        self,
        agent: AgentRegistrationVersion,
        tool: ToolOperationRegistrationVersion,
    ) -> bool:
        return (
            agent.status == RegistrationStatus.ACTIVE
            and tool.status == RegistrationStatus.ACTIVE
            and self.agent_registration_version_id == agent.version_id
            and self.agent_registration_hash == agent.content_hash
            and self.tool_operation_registration_version_id == tool.version_id
            and self.tool_operation_registration_hash == tool.content_hash
            and self.adapter_capability_version == tool.adapter_capability_version
        )
