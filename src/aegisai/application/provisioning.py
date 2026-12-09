"""Development credential provisioning for M1 (T03).

``DevelopmentCredentialIssuer`` creates an ``AGENT_SERVICE`` credential for an existing
AGENT or SERVICE principal in an explicitly permitted development environment, and
returns the plaintext token ``aegis_dev_<credential_id>.<secret>`` exactly once. The
token authenticates through T02's ``DevelopmentApiKeyResolver`` as
``Authorization: Bearer <token>``.

Rules this module keeps:

* The secret comes from T01 ``generate_secret()``; only its T01 salted hash is stored.
* The plaintext token is held only by the returned ``IssuedDevelopmentCredential``. It
  is excluded from ``repr`` and is never logged, persisted or placed in any message.
* TTL and scopes are validated before any database I/O. Every credential expires,
  at most 30 days after issuance.
* Principal validation and credential insertion happen in one transaction. No
  exception is raised inside that transaction; decisions are raised after it closes.
* Rejections (``ProvisioningRejected``) are kept distinct from storage failures
  (``ProvisioningUnavailable``). No token is returned unless the insert committed.
* No audit event is written and nothing is logged.

Known limitation: T02's resolver does not check principal type. The AGENT/SERVICE
restriction here governs issuance only; a credential inserted by other means is not
covered by it.

This helper is for development use only and makes no production-readiness claim.
Callers must not call ``issue()`` inside an open transaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from uuid import uuid4

from aegisai.application.authentication import (
    ACCEPTED_CREDENTIAL_TYPE,
    PERMITTED_DEVELOPMENT_ENVIRONMENTS,
)
from aegisai.application.evaluation import SystemTrustedClock, TrustedClock
from aegisai.domain.enums import CredentialStatus, PrincipalType
from aegisai.identity.models import Credential, Principal
from aegisai.identity.secrets import generate_secret, hash_secret
from aegisai.storage.errors import PersistenceError
from aegisai.storage.ports import Database

MAX_TTL: Final = timedelta(days=30)
PERMITTED_PRINCIPAL_TYPES: Final = frozenset({PrincipalType.AGENT, PrincipalType.SERVICE})
CREDENTIAL_ID_PREFIX: Final = "devcred_"
TOKEN_PREFIX: Final = "aegis_dev_"
_PRODUCTION_NAMES: Final = frozenset({"production", "prod"})


class RejectionReason(StrEnum):
    PRINCIPAL_NOT_FOUND = "principal not found"
    PRINCIPAL_INACTIVE = "principal is inactive"
    PRINCIPAL_TYPE_NOT_PERMITTED = "principal type is not permitted for development credentials"
    ENVIRONMENT_NOT_PERMITTED = "principal environment is not permitted for development credentials"


class ProvisioningError(Exception):
    """Base class for provisioning failures. Messages are fixed text."""

    message = "credential provisioning failed"

    def __init__(self) -> None:
        super().__init__(self.message)


class ProvisioningRejected(ProvisioningError):
    def __init__(self, reason: RejectionReason) -> None:
        self.reason = reason
        Exception.__init__(self, reason.value)


class ProvisioningUnavailable(ProvisioningError):
    message = "credential provisioning unavailable"


@dataclass(frozen=True)
class IssuedDevelopmentCredential:
    """The result of one issuance. ``token`` is the only copy of the secret."""

    credential_id: str
    principal_id: str
    expires_at: datetime
    token: str = field(repr=False)


def _validated_allowlist(allowed_environments: object) -> frozenset[str]:
    # Exact types only: a subclass could override membership, hashing or equality.
    if type(allowed_environments) is not frozenset:
        raise TypeError("allowed_environments must be a frozenset of environment names")
    if not allowed_environments:
        raise ValueError("allowed_environments must not be empty")
    for environment in allowed_environments:
        if type(environment) is not str:
            raise TypeError("allowed_environments must contain only strings")
        if environment.strip().casefold() in _PRODUCTION_NAMES:
            raise ValueError("production environments cannot be allowed")
        if environment not in PERMITTED_DEVELOPMENT_ENVIRONMENTS:
            raise ValueError("environment is not approved for development credentials")
    return allowed_environments


def _validate_ttl(ttl: object) -> timedelta:
    # Exact type only: a subclass could override comparison or arithmetic.
    if type(ttl) is not timedelta:
        raise TypeError("ttl must be a timedelta")
    if ttl <= timedelta(0):
        raise ValueError("ttl must be positive")
    if ttl > MAX_TTL:
        raise ValueError("ttl must not exceed 30 days")
    return ttl


def _validate_scopes(scopes: object) -> frozenset[str]:
    if not isinstance(scopes, frozenset):
        raise TypeError("scopes must be a frozenset of scope names")
    if not scopes:
        raise ValueError("scopes must not be empty")
    if not all(isinstance(scope, str) and scope for scope in scopes):
        raise ValueError("scopes must be non-empty strings")
    return scopes


class DevelopmentCredentialIssuer:
    """Issues development API-key credentials. Development use only."""

    def __init__(
        self,
        database: Database,
        *,
        allowed_environments: frozenset[str],
        clock: TrustedClock | None = None,
    ) -> None:
        self._database = database
        self._allowed_environments = _validated_allowlist(allowed_environments)
        self._clock = clock or SystemTrustedClock()

    def _rejection(self, principal: Principal | None) -> RejectionReason | None:
        if principal is None:
            return RejectionReason.PRINCIPAL_NOT_FOUND
        if not principal.active:
            return RejectionReason.PRINCIPAL_INACTIVE
        if principal.principal_type not in PERMITTED_PRINCIPAL_TYPES:
            return RejectionReason.PRINCIPAL_TYPE_NOT_PERMITTED
        if principal.environment not in self._allowed_environments:
            return RejectionReason.ENVIRONMENT_NOT_PERMITTED
        return None

    def issue(
        self, principal_id: str, *, scopes: frozenset[str], ttl: timedelta
    ) -> IssuedDevelopmentCredential:
        # Validation before any database I/O.
        if not isinstance(principal_id, str) or not principal_id:
            raise ValueError("principal_id must be a non-empty string")
        ttl = _validate_ttl(ttl)
        scopes = _validate_scopes(scopes)
        now = self._clock.now_utc()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ProvisioningUnavailable()

        expires_at = now + ttl
        credential_id = f"{CREDENTIAL_ID_PREFIX}{uuid4().hex}"
        secret = generate_secret()
        # Credential validation (including wildcard-scope rejection) also precedes I/O.
        credential = Credential(
            credential_id=credential_id,
            principal_id=principal_id,
            credential_type=ACCEPTED_CREDENTIAL_TYPE,
            status=CredentialStatus.ACTIVE,
            credential_hash=hash_secret(secret),
            scopes=scopes,
            issued_at=now,
            expires_at=expires_at,
        )

        # One transaction: validate the principal and insert. Nothing is raised inside.
        rejection: RejectionReason | None = None
        corrupt = False
        try:
            with self._database.transaction() as repositories:
                principal = repositories.principals.get(principal_id)
                # Integrity first: a record stored under another ID is corrupt,
                # whatever its eligibility fields say.
                if principal is not None and principal.principal_id != principal_id:
                    corrupt = True
                else:
                    rejection = self._rejection(principal)
                    if rejection is None:
                        repositories.credentials.insert(credential)
        except PersistenceError:
            raise ProvisioningUnavailable() from None

        if rejection is not None:
            raise ProvisioningRejected(rejection)
        if corrupt:
            raise ProvisioningUnavailable()
        return IssuedDevelopmentCredential(
            credential_id=credential_id,
            principal_id=principal_id,
            expires_at=expires_at,
            token=f"{TOKEN_PREFIX}{credential_id}.{secret}",
        )
