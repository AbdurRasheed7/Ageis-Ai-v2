"""Development API-key authentication for M1 (T02).

``DevelopmentApiKeyResolver`` turns an ``Authorization`` header value of the form
``Bearer aegis_dev_<credential_id>.<secret>`` into an ``AuthenticatedCaller``
derived only from stored credential and principal records.

Rules this module keeps:

* The credential ID is only a lookup handle. A caller is returned only after the
  secret verifies against the stored salted hash (T01 ``verify_secret``).
* Identity, tenant and environment come from the stored principal reached through
  ``credential.principal_id``; nothing else supplied by a request is consulted.
* Only ``AGENT_SERVICE`` credentials are accepted, and only for principals whose
  environment is in an explicit, exact-match, development-only allowlist.
* Every credential or principal failure raises the same ``AuthenticationInvalid``;
  storage failures and corrupt records raise ``AuthenticationUnavailable``.
* Nothing is written, logged or audited. Secrets, tokens, hashes and headers are
  never stored on any object or placed in any message.

Transaction ordering: ``resolve()`` opens one short read transaction, closes it, and
only then makes its decisions. Callers must call ``resolve()`` outside any open
transaction and must let it return before ``EvaluationService.evaluate()`` starts.

Timing: unknown credential IDs are verified against a precomputed dummy hash, which
reduces the obvious timing difference between unknown and known IDs. It does not
eliminate timing side channels (database lookups, branching and parsing still differ),
and nothing here is constant-time.

This resolver is for development use only. A production startup refusal belongs to
the future API integration task.
"""

from __future__ import annotations

import re
from typing import Final, Protocol

from pydantic import Field

from aegisai.application.evaluation import SystemTrustedClock, TrustedClock
from aegisai.domain.enums import CredentialType
from aegisai.domain.value_objects import DomainModel
from aegisai.identity.models import Principal, credential_is_active
from aegisai.identity.secrets import generate_secret, hash_secret, verify_secret
from aegisai.storage.errors import PersistenceError
from aegisai.storage.ports import Database

# Adding an environment here requires separate owner approval (T02-Q11).
PERMITTED_DEVELOPMENT_ENVIRONMENTS: Final[frozenset[str]] = frozenset({"sandbox"})
ACCEPTED_CREDENTIAL_TYPE: Final = CredentialType.AGENT_SERVICE

MAX_AUTHORIZATION_LENGTH: Final = 512
_TOKEN_PREFIX: Final = "Bearer aegis_dev_"
_CREDENTIAL_ID_PATTERN: Final = re.compile(r"[A-Za-z0-9_-]{1,128}")
_PRODUCTION_NAMES: Final = frozenset({"production", "prod"})

# Verified against when the credential ID is unknown, so that path still parses a
# well-formed hash, derives a digest and compares it.
_DUMMY_HASH: Final = hash_secret(generate_secret())


class AuthenticationError(Exception):
    """Base class for authentication failures. Messages are fixed text."""

    message = "authentication failed"

    def __init__(self) -> None:
        super().__init__(self.message)


class AuthenticationRequired(AuthenticationError):
    message = "authentication required"


class AuthenticationInvalid(AuthenticationError):
    message = "invalid credentials"


class AuthenticationUnavailable(AuthenticationError):
    message = "authentication unavailable"


class AuthenticatedCaller(DomainModel):
    """A caller resolved from stored records. Holds no secret and no stored hash."""

    principal: Principal
    credential_id: str = Field(min_length=1)


class PrincipalResolver(Protocol):
    def resolve(self, authorization: str | None) -> AuthenticatedCaller: ...


def _validated_allowlist(allowed_environments: object) -> frozenset[str]:
    if not isinstance(allowed_environments, frozenset):
        raise TypeError("allowed_environments must be a frozenset of environment names")
    if not allowed_environments:
        raise ValueError("allowed_environments must not be empty")
    for environment in allowed_environments:
        if not isinstance(environment, str):
            raise TypeError("allowed_environments must contain only strings")
        if environment.strip().casefold() in _PRODUCTION_NAMES:
            raise ValueError("production environments cannot be allowed")
        if environment not in PERMITTED_DEVELOPMENT_ENVIRONMENTS:
            raise ValueError("environment is not approved for development API keys")
    return allowed_environments


def _parse(authorization: str) -> tuple[str, str] | None:
    if len(authorization) > MAX_AUTHORIZATION_LENGTH or not authorization.isascii():
        return None
    if not authorization.startswith(_TOKEN_PREFIX):
        return None
    credential_id, separator, secret = authorization[len(_TOKEN_PREFIX) :].partition(".")
    if not separator or not secret or "." in secret:
        return None
    if _CREDENTIAL_ID_PATTERN.fullmatch(credential_id) is None:
        return None
    # The secret's canonical form is enforced by verify_secret().
    return credential_id, secret


class DevelopmentApiKeyResolver:
    """Resolves development API keys. Development use only."""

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

    def resolve(self, authorization: str | None) -> AuthenticatedCaller:
        if not authorization:
            raise AuthenticationRequired()
        parsed = _parse(authorization)
        if parsed is None:
            raise AuthenticationInvalid()
        credential_id, secret = parsed

        # Read phase: reads only; no decisions are taken while the transaction is open.
        try:
            with self._database.transaction() as repositories:
                credential = repositories.credentials.get(credential_id)
                principal = (
                    repositories.principals.get(credential.principal_id)
                    if credential is not None
                    else None
                )
        except PersistenceError:
            raise AuthenticationUnavailable() from None

        # Decide phase: the transaction is closed.
        stored_hash = credential.credential_hash if credential is not None else _DUMMY_HASH
        secret_ok = verify_secret(secret, stored_hash)
        del secret
        if credential is None or not secret_ok:
            raise AuthenticationInvalid()
        if credential.credential_id != credential_id:
            raise AuthenticationInvalid()
        if credential.credential_type != ACCEPTED_CREDENTIAL_TYPE:
            raise AuthenticationInvalid()

        now = self._clock.now_utc()
        if now.tzinfo is None or now.utcoffset() is None:
            raise AuthenticationUnavailable()
        try:
            active = credential_is_active(credential, now)
        except TypeError:
            # A stored naive timestamp is a corrupt record, not a caller error.
            raise AuthenticationUnavailable() from None
        if not active:
            raise AuthenticationInvalid()

        if principal is None or not principal.active:
            raise AuthenticationInvalid()
        if principal.principal_id != credential.principal_id:
            raise AuthenticationInvalid()
        if principal.environment not in self._allowed_environments:
            raise AuthenticationInvalid()

        return AuthenticatedCaller(principal=principal, credential_id=credential.credential_id)
