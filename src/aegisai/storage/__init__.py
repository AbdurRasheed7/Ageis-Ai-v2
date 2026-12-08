"""Persistence ports and the initial SQLite implementation."""

from .errors import (
    AuthorizationPersistenceError,
    IdempotencyConflictError,
    PersistenceError,
    StaleUpdateError,
    UniqueConstraintError,
)
from .models import AuditEventRecord, IdempotencyRecord, ScopedIdempotencyRecord
from .sqlite import SQLiteDatabase

__all__ = [
    "AuditEventRecord",
    "AuthorizationPersistenceError",
    "IdempotencyConflictError",
    "IdempotencyRecord",
    "ScopedIdempotencyRecord",
    "PersistenceError",
    "SQLiteDatabase",
    "StaleUpdateError",
    "UniqueConstraintError",
]
