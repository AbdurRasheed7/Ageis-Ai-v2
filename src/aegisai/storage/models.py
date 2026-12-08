from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import dataclass

from pydantic import Field

from aegisai.domain.value_objects import DomainModel


class IdempotencyRecord(DomainModel):
    principal_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    endpoint: str = Field(min_length=1)
    key: str = Field(min_length=1)
    request_hash: str = Field(min_length=1)
    result_type: str = Field(min_length=1)
    result_id: str = Field(min_length=1)
    created_at: datetime
    expires_at: datetime | None = None


class ScopedIdempotencyRecord(DomainModel):
    acting_principal_id: str = Field(min_length=1)
    subject_principal_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    environment: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    endpoint: str = Field(min_length=1)
    key: str = Field(min_length=1)
    request_hash: str = Field(min_length=1)
    result_type: str = Field(min_length=1)
    result_id: str = Field(min_length=1)
    created_at: datetime
    expires_at: datetime | None = None
    scope_version: int = Field(default=2, ge=2)


class AuditEventRecord(DomainModel):
    event_id: str = Field(min_length=1)
    stream_id: str = Field(min_length=1)
    event_type: str = Field(min_length=1)
    actor_principal_id: str | None = None
    subject_principal_id: str | None = None
    payload: dict[str, object] = Field(default_factory=dict)
    occurred_at: datetime
    durable_sequence: int | None = None
    previous_event_hash: str | None = None
    event_hash: str = Field(min_length=1)

    @classmethod
    def now(
        cls,
        *,
        event_id: str,
        stream_id: str,
        event_type: str,
        payload: dict[str, object] | None = None,
        actor_principal_id: str | None = None,
        subject_principal_id: str | None = None,
        event_hash: str,
    ) -> "AuditEventRecord":
        return cls(
            event_id=event_id,
            stream_id=stream_id,
            event_type=event_type,
            actor_principal_id=actor_principal_id,
            subject_principal_id=subject_principal_id,
            payload=payload or {},
            occurred_at=datetime.now(timezone.utc),
            event_hash=event_hash,
        )


@dataclass(frozen=True)
class AuditVerificationResult:
    """Read-only result for internal SQLite audit-chain verification."""

    valid: bool
    status: str
    checked_events: int
    sequence: int | None = None
    detail: str | None = None
