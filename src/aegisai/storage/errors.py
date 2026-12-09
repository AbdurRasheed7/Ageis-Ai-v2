class PersistenceError(RuntimeError):
    """A required durable operation could not be completed."""


class UniqueConstraintError(PersistenceError):
    """A durable uniqueness constraint was violated."""


class ActionFingerprintCollisionError(UniqueConstraintError):
    """The global action-fingerprint uniqueness constraint was violated."""


class IdempotencyConflictError(UniqueConstraintError):
    """An idempotency key was reused with a different request hash."""


class StaleUpdateError(PersistenceError):
    """A compare-and-set update observed a stale lifecycle projection."""


class AuthorizationPersistenceError(PersistenceError):
    """A workflow attempted to persist an execution without valid authorization context."""


class EvaluationCommitExpiredError(PersistenceError):
    """The evaluation deadline elapsed before the transaction could commit."""


class EvaluationClockInconsistentError(PersistenceError):
    """The trusted UTC clock moved backwards during an evaluation commit."""


class MigrationError(PersistenceError):
    """The database schema could not be initialized or migrated."""


class InvalidPersistedRecordError(PersistenceError):
    """A persisted JSON record cannot be safely decoded or validated."""


class NestedTransactionError(PersistenceError):
    """A transaction was requested while the same thread already holds one on this database."""
