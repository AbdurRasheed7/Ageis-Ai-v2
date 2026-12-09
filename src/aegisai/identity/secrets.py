"""Development API-key secret generation, hashing and verification (M1-T01).

Owner decision M1-Q-03: versioned salted SHA-256 over 256-bit cryptographically
random secrets, a unique random salt per credential, and ``hmac.compare_digest``
for verification.

Stored hash format::

    sha256-salted$v1$<salt: 64 lowercase hex chars>$<digest: 64 lowercase hex chars>

where ``digest = SHA-256(DOMAIN || salt || secret_bytes)``.

A fast hash is acceptable only because secrets are high-entropy random values;
``hash_secret`` therefore refuses any secret that is not in the format produced
by ``generate_secret``. Verification never raises on malformed input: it fails
closed and returns ``False``. No function includes secret material in an
exception message or return value other than ``generate_secret``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets

SCHEME = "sha256-salted"
VERSION = "v1"
SECRET_BYTES = 32
SALT_BYTES = 32
_DOMAIN = b"aegisai.credential-secret.v1\x00"
_SECRET_LENGTH = 43  # unpadded URL-safe base64 of 32 bytes
_HEX_DIGITS = frozenset("0123456789abcdef")
_DUMMY_SALT = bytes(SALT_BYTES)
_DUMMY_EXPECTED = bytes(hashlib.sha256().digest_size)


def generate_secret() -> str:
    """Return a new 256-bit cryptographically random secret (URL-safe, unpadded)."""
    return secrets.token_urlsafe(SECRET_BYTES)


def _decode_secret(secret: object) -> bytes | None:
    if not isinstance(secret, str) or len(secret) != _SECRET_LENGTH:
        return None
    try:
        raw = base64.urlsafe_b64decode(secret + "=")
    except (binascii.Error, ValueError):
        return None
    if len(raw) != SECRET_BYTES:
        return None
    # Reject non-canonical encodings so one secret has exactly one string form.
    if base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != secret:
        return None
    return raw


def _digest(salt: bytes, secret_bytes: bytes) -> bytes:
    return hashlib.sha256(_DOMAIN + salt + secret_bytes).digest()


def _parse_hex(value: str, expected_bytes: int) -> bytes | None:
    if len(value) != expected_bytes * 2 or not set(value) <= _HEX_DIGITS:
        return None
    return bytes.fromhex(value)


def _parse_stored_hash(stored_hash: object) -> tuple[bytes, bytes] | None:
    if not isinstance(stored_hash, str):
        return None
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != SCHEME or parts[1] != VERSION:
        return None
    salt = _parse_hex(parts[2], SALT_BYTES)
    expected = _parse_hex(parts[3], hashlib.sha256().digest_size)
    if salt is None or expected is None:
        return None
    return salt, expected


def hash_secret(secret: str) -> str:
    """Hash a secret produced by ``generate_secret`` with a fresh random salt."""
    secret_bytes = _decode_secret(secret)
    if secret_bytes is None:
        raise ValueError("secret must be a 256-bit value produced by generate_secret()")
    salt = secrets.token_bytes(SALT_BYTES)
    return f"{SCHEME}${VERSION}${salt.hex()}${_digest(salt, secret_bytes).hex()}"


def verify_secret(secret: object, stored_hash: object) -> bool:
    """Return True only if ``secret`` matches a well-formed ``stored_hash``.

    Malformed secrets or hashes (including legacy placeholder values) never
    match. The final match uses ``hmac.compare_digest``. On malformed input a
    dummy digest and comparison are still computed; this only reduces obvious
    timing differences between malformed and well-formed input. It does not
    make the whole operation constant-time: parsing, validation and branching
    still take different paths, so timing side channels are reduced, not
    eliminated.
    """
    parsed = _parse_stored_hash(stored_hash)
    secret_bytes = _decode_secret(secret)
    if parsed is None or secret_bytes is None:
        hmac.compare_digest(_digest(_DUMMY_SALT, secret_bytes or b""), _DUMMY_EXPECTED)
        return False
    salt, expected = parsed
    return hmac.compare_digest(_digest(salt, secret_bytes), expected)
