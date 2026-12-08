from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from typing import Callable

from aegisai.domain.fingerprints import content_hash
from aegisai.domain.value_objects import ResourceIdentity, resource_identity_value


class ResourceStoreError(RuntimeError):
    """A document-store operation was rejected at the resource boundary."""


class ResourceStoreUnavailable(ResourceStoreError):
    """The resource store could not establish or persist an operation result."""


@dataclass(frozen=True)
class FenceRegistration:
    resource_key: str
    fence_token: str
    fencing_epoch: int
    lease_expires_at: datetime


@dataclass(frozen=True)
class DocumentOperationResult:
    status: str
    operation_occurred: bool | None
    invocation_token: str
    resulting_version: int | None = None
    detail: str | None = None


class MockDocumentStore:
    """A private, transactionally serialized versioned document resource."""

    def __init__(
        self,
        path: str = ":memory:",
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA busy_timeout = 5000")
        self._lock = RLock()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._initialize()

    def _initialize(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents(
                resource_key TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                environment TEXT NOT NULL,
                collection_id TEXT NOT NULL,
                document_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                content_json TEXT NOT NULL,
                content_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS resource_fences(
                fence_token TEXT PRIMARY KEY,
                resource_key TEXT NOT NULL,
                execution_attempt_id TEXT NOT NULL,
                invocation_token TEXT NOT NULL UNIQUE,
                worker_id TEXT NOT NULL,
                fencing_epoch INTEGER NOT NULL,
                lease_expires_at TEXT NOT NULL,
                status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_resource_fences_resource
                ON resource_fences(resource_key, fencing_epoch);
            CREATE TABLE IF NOT EXISTS invocation_receipts(
                invocation_token TEXT PRIMARY KEY,
                resource_key TEXT NOT NULL,
                operation TEXT,
                expected_version INTEGER,
                content_hash TEXT,
                fence_token TEXT,
                fencing_epoch INTEGER,
                status TEXT NOT NULL,
                resulting_version INTEGER,
                detail TEXT
            );
            CREATE TABLE IF NOT EXISTS resource_clock(
                clock_id INTEGER PRIMARY KEY CHECK(clock_id = 1),
                last_observed_at TEXT
            );
            INSERT OR IGNORE INTO resource_clock(clock_id, last_observed_at) VALUES (1, NULL);
            """
        )
        receipt_columns = {
            row["name"]
            for row in self._connection.execute("PRAGMA table_info(invocation_receipts)").fetchall()
        }
        for column, definition in (
            ("operation", "TEXT"),
            ("expected_version", "INTEGER"),
            ("content_hash", "TEXT"),
            ("fence_token", "TEXT"),
            ("fencing_epoch", "INTEGER"),
        ):
            if column not in receipt_columns:
                self._connection.execute(
                    f"ALTER TABLE invocation_receipts ADD COLUMN {column} {definition}"
                )

    @staticmethod
    def _validate_utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None):
            raise ResourceStoreError("resource timestamp must be UTC")
        return value

    def _trusted_now(self) -> datetime:
        try:
            raw_now = self._clock() if callable(self._clock) else self._clock.now_utc()  # type: ignore[attr-defined]
            now = self._validate_utc(raw_now)
        except Exception as error:
            raise ResourceStoreUnavailable("resource clock is unavailable") from error
        previous = self._connection.execute(
            "SELECT last_observed_at FROM resource_clock WHERE clock_id = 1"
        ).fetchone()["last_observed_at"]
        if previous is not None and now < datetime.fromisoformat(previous):
            raise ResourceStoreUnavailable("resource clock moved backwards")
        self._connection.execute(
            "UPDATE resource_clock SET last_observed_at = ? WHERE clock_id = 1",
            (now.isoformat(),),
        )
        return now

    @staticmethod
    def _decode_identity(identity: ResourceIdentity) -> tuple[str, str, str, str, str]:
        if identity.kind != "mock_document":
            raise ResourceStoreError("unsupported document resource kind")
        try:
            parsed = json.loads(identity.canonical_id)
        except json.JSONDecodeError as error:
            raise ResourceStoreError("document identity is not canonical JSON") from error
        if set(parsed) != {"collection", "document", "environment", "tenant"}:
            raise ResourceStoreError("document identity fields are invalid")
        values = {
            key: resource_identity_value(parsed[key], key)
            for key in ("tenant", "environment", "collection", "document")
        }
        canonical = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if canonical != identity.canonical_id:
            raise ResourceStoreError("document identity is not canonical JSON")
        return (
            identity.canonical_id,
            values["tenant"],
            values["environment"],
            values["collection"],
            values["document"],
        )

    @staticmethod
    def _dump_content(content: dict[str, object]) -> str:
        return json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def seed_document(
        self,
        identity: ResourceIdentity,
        content: dict[str, object],
        *,
        version: int = 1,
    ) -> None:
        resource_key, tenant, environment, collection, document = self._decode_identity(identity)
        content_json = self._dump_content(content)
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO documents(resource_key, tenant_id, environment, collection_id,
                    document_id, version, content_json, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resource_key,
                    tenant,
                    environment,
                    collection,
                    document,
                    version,
                    content_json,
                    content_hash(content),
                ),
            )

    def read_document(self, identity: ResourceIdentity) -> tuple[int, dict[str, object]]:
        resource_key, *_ = self._decode_identity(identity)
        row = self._connection.execute(
            "SELECT version, content_json FROM documents WHERE resource_key = ?", (resource_key,)
        ).fetchone()
        if row is None:
            raise ResourceStoreError("document does not exist")
        return row["version"], json.loads(row["content_json"])

    def validate_identity(self, identity: ResourceIdentity) -> None:
        self._decode_identity(identity)

    def identity_context(self, identity: ResourceIdentity) -> tuple[str, str]:
        _, tenant, environment, _, _ = self._decode_identity(identity)
        return tenant, environment

    def register_fence(
        self,
        identity: ResourceIdentity,
        *,
        execution_attempt_id: str,
        worker_id: str,
        invocation_token: str,
        fence_token: str,
        lease_expires_at: datetime,
    ) -> FenceRegistration:
        resource_key, *_ = self._decode_identity(identity)
        lease_expires_at = self._validate_utc(lease_expires_at)
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                now = self._trusted_now()
                if lease_expires_at <= now:
                    raise ResourceStoreError("resource lease is already expired")
                row = self._connection.execute(
                    "SELECT COALESCE(MAX(fencing_epoch), 0) + 1 AS next_epoch FROM resource_fences WHERE resource_key = ?",
                    (resource_key,),
                ).fetchone()
                epoch = row["next_epoch"]
                self._connection.execute(
                    """
                    INSERT INTO resource_fences(
                        fence_token, resource_key, execution_attempt_id, invocation_token,
                        worker_id, fencing_epoch, lease_expires_at, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
                    """,
                    (
                        fence_token,
                        resource_key,
                        execution_attempt_id,
                        invocation_token,
                        worker_id,
                        epoch,
                        lease_expires_at.isoformat(),
                    ),
                )
                self._connection.commit()
                return FenceRegistration(resource_key, fence_token, epoch, lease_expires_at)
            except ResourceStoreError:
                self._connection.rollback()
                raise
            except sqlite3.Error as error:
                self._connection.rollback()
                raise ResourceStoreUnavailable("fence registration failed") from error

    def revoke_fence(self, fence_token: str) -> bool:
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                updated = self._connection.execute(
                    "UPDATE resource_fences SET status = 'REVOKED' WHERE fence_token = ? AND status = 'ACTIVE'",
                    (fence_token,),
                ).rowcount
                self._connection.commit()
                return updated == 1
            except sqlite3.Error as error:
                self._connection.rollback()
                raise ResourceStoreUnavailable("fence revocation failed") from error

    def fence_status(self, fence_token: str) -> str | None:
        try:
            row = self._connection.execute(
                "SELECT status FROM resource_fences WHERE fence_token = ?", (fence_token,)
            ).fetchone()
            return row["status"] if row else None
        except sqlite3.Error as error:
            raise ResourceStoreUnavailable("fence status unavailable") from error

    def apply_update(
        self,
        identity: ResourceIdentity,
        *,
        content: dict[str, object],
        expected_version: int,
        invocation_token: str,
        fence_token: str,
        fencing_epoch: int,
        operation: str = "update_document",
    ) -> DocumentOperationResult:
        resource_key, *_ = self._decode_identity(identity)
        if operation != "update_document":
            raise ResourceStoreError("unsupported document operation")
        try:
            content_json = self._dump_content(content)
            requested_content_hash = content_hash(content)
        except (TypeError, ValueError) as error:
            raise ResourceStoreError("document content is not canonical JSON") from error
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                existing = self._connection.execute(
                    """
                    SELECT resource_key, operation, expected_version, content_hash,
                           fence_token, fencing_epoch, status, resulting_version, detail
                    FROM invocation_receipts WHERE invocation_token = ?
                    """,
                    (invocation_token,),
                ).fetchone()
                if existing is not None:
                    if any(
                        existing[column] is None
                        for column in (
                            "operation",
                            "expected_version",
                            "content_hash",
                            "fence_token",
                            "fencing_epoch",
                        )
                    ):
                        raise ResourceStoreUnavailable("invocation receipt binding is unavailable")
                    if (
                        existing["resource_key"] != resource_key
                        or existing["operation"] != operation
                        or existing["expected_version"] != expected_version
                        or existing["content_hash"] != requested_content_hash
                        or existing["fence_token"] != fence_token
                        or existing["fencing_epoch"] != fencing_epoch
                    ):
                        self._connection.commit()
                        return DocumentOperationResult(
                            "REJECTED_INVOCATION_BINDING",
                            False,
                            invocation_token,
                            detail="invocation token binding does not match",
                        )
                    self._connection.commit()
                    return DocumentOperationResult(
                        existing["status"],
                        existing["status"] == "APPLIED",
                        invocation_token,
                        existing["resulting_version"],
                        existing["detail"],
                    )

                try:
                    now = self._trusted_now()
                except ResourceStoreUnavailable as error:
                    self._insert_receipt(
                        invocation_token,
                        resource_key,
                        operation,
                        expected_version,
                        requested_content_hash,
                        fence_token,
                        fencing_epoch,
                        "REJECTED_CLOCK_UNTRUSTED",
                        None,
                        str(error),
                    )
                    self._connection.commit()
                    return DocumentOperationResult(
                        "REJECTED_CLOCK_UNTRUSTED", False, invocation_token, detail=str(error)
                    )

                fence = self._connection.execute(
                    "SELECT * FROM resource_fences WHERE fence_token = ? AND resource_key = ?",
                    (fence_token, resource_key),
                ).fetchone()
                if fence is None:
                    result = self._reject(
                        invocation_token, resource_key, operation, expected_version,
                        requested_content_hash, fence_token, fencing_epoch,
                        "REJECTED_REVOKED", "unknown fence"
                    )
                    self._connection.commit()
                    return result
                if fence["fencing_epoch"] != fencing_epoch or fence["status"] != "ACTIVE":
                    result = self._reject(
                        invocation_token, resource_key, operation, expected_version,
                        requested_content_hash, fence_token, fencing_epoch,
                        "REJECTED_REVOKED", "fence is not active"
                    )
                    self._connection.commit()
                    return result
                lease_expiry = datetime.fromisoformat(fence["lease_expires_at"])
                if now >= lease_expiry:
                    self._connection.execute(
                        "UPDATE resource_fences SET status = 'EXPIRED' WHERE fence_token = ?",
                        (fence_token,),
                    )
                    result = self._reject(
                        invocation_token, resource_key, operation, expected_version,
                        requested_content_hash, fence_token, fencing_epoch,
                        "REJECTED_EXPIRED", "lease expired"
                    )
                    self._connection.commit()
                    return result

                document = self._connection.execute(
                    "SELECT version FROM documents WHERE resource_key = ?", (resource_key,)
                ).fetchone()
                if document is None:
                    result = self._reject(
                        invocation_token, resource_key, operation, expected_version,
                        requested_content_hash, fence_token, fencing_epoch,
                        "REJECTED_RESOURCE", "document missing"
                    )
                    self._connection.commit()
                    return result
                if document["version"] != expected_version:
                    result = self._reject(
                        invocation_token, resource_key, operation, expected_version,
                        requested_content_hash, fence_token, fencing_epoch,
                        "REJECTED_COMPARE_AND_SET",
                        f"expected version {expected_version}",
                        document["version"],
                    )
                    self._connection.commit()
                    return result
                new_version = expected_version + 1
                self._connection.execute(
                    "UPDATE documents SET version = ?, content_json = ?, content_hash = ? WHERE resource_key = ? AND version = ?",
                    (new_version, content_json, requested_content_hash, resource_key, expected_version),
                )
                self._insert_receipt(
                    invocation_token, resource_key, operation, expected_version,
                    requested_content_hash, fence_token, fencing_epoch,
                    "APPLIED", new_version, None
                )
                self._connection.commit()
                return DocumentOperationResult("APPLIED", True, invocation_token, new_version)
            except (ResourceStoreError, ResourceStoreUnavailable):
                self._connection.rollback()
                raise
            except sqlite3.Error as error:
                self._connection.rollback()
                raise ResourceStoreUnavailable("document operation could not be established") from error
            except Exception as error:
                self._connection.rollback()
                raise ResourceStoreUnavailable("document operation could not be established") from error

    def _insert_receipt(
        self,
        invocation_token: str,
        resource_key: str,
        operation: str,
        expected_version: int,
        requested_content_hash: str,
        fence_token: str,
        fencing_epoch: int,
        status: str,
        resulting_version: int | None,
        detail: str | None,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO invocation_receipts(
                invocation_token, resource_key, operation, expected_version,
                content_hash, fence_token, fencing_epoch, status, resulting_version, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                invocation_token, resource_key, operation, expected_version,
                requested_content_hash, fence_token, fencing_epoch,
                status, resulting_version, detail,
            ),
        )

    def _reject(
        self,
        invocation_token: str,
        resource_key: str,
        operation: str,
        expected_version: int,
        requested_content_hash: str,
        fence_token: str,
        fencing_epoch: int,
        status: str,
        detail: str,
        resulting_version: int | None = None,
    ) -> DocumentOperationResult:
        self._insert_receipt(
            invocation_token, resource_key, operation, expected_version,
            requested_content_hash, fence_token, fencing_epoch,
            status, resulting_version, detail,
        )
        return DocumentOperationResult(status, False, invocation_token, resulting_version, detail)

    def receipt(
        self,
        invocation_token: str,
        *,
        identity: ResourceIdentity | None = None,
        operation: str | None = None,
        expected_version: int | None = None,
        requested_content_hash: str | None = None,
        fence_token: str | None = None,
        fencing_epoch: int | None = None,
    ) -> DocumentOperationResult | None:
        try:
            row = self._connection.execute(
                "SELECT * FROM invocation_receipts WHERE invocation_token = ?",
                (invocation_token,),
            ).fetchone()
        except sqlite3.Error as error:
            raise ResourceStoreUnavailable("invocation receipt unavailable") from error
        if row is not None and identity is not None:
            resource_key, *_ = self._decode_identity(identity)
            if any(
                row[column] is None
                for column in ("operation", "expected_version", "content_hash", "fence_token", "fencing_epoch")
            ):
                raise ResourceStoreUnavailable("invocation receipt binding is unavailable")
            if (
                row["resource_key"] != resource_key
                or row["operation"] != operation
                or row["expected_version"] != expected_version
                or row["content_hash"] != requested_content_hash
                or row["fence_token"] != fence_token
                or row["fencing_epoch"] != fencing_epoch
            ):
                raise ResourceStoreError("invocation receipt binding does not match")
        return (
            DocumentOperationResult(
                row["status"],
                row["status"] == "APPLIED",
                invocation_token,
                row["resulting_version"],
                row["detail"],
            )
            if row
            else None
        )

    def close(self) -> None:
        self._connection.close()
