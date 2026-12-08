from __future__ import annotations

from datetime import datetime

from aegisai.domain.enums import RegistrationStatus
from aegisai.domain.registrations import AgentRegistrationVersion, ToolOperationRegistrationVersion


def registration_is_active(registration: object, now: datetime) -> bool:
    status = getattr(registration, "status", None)
    if status != RegistrationStatus.ACTIVE:
        return False
    start = getattr(registration, "effective_from", None)
    end = getattr(registration, "effective_until", None)
    return not (start is not None and now < start) and not (end is not None and now >= end)


def registration_binding_is_current(
    agent: AgentRegistrationVersion,
    tool: ToolOperationRegistrationVersion,
    *,
    tool_operation_registration_version_id: str,
    now: datetime,
) -> bool:
    return (
        registration_is_active(agent, now)
        and registration_is_active(tool, now)
        and tool.version_id == tool_operation_registration_version_id
        and tool.version_id in agent.tool_operation_version_ids
    )
