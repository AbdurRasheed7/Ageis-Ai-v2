from __future__ import annotations

import ast
import base64
import hashlib
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from aegisai.identity import secrets as credential_secrets
from aegisai.identity.secrets import (
    SALT_BYTES,
    SCHEME,
    SECRET_BYTES,
    VERSION,
    generate_secret,
    hash_secret,
    verify_secret,
)

MODULE_PATH = Path(credential_secrets.__file__)


def _secret_from_bytes(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def test_generated_secret_is_256_bit_url_safe_value() -> None:
    secret = generate_secret()
    assert len(secret) == 43
    assert len(base64.urlsafe_b64decode(secret + "=")) == SECRET_BYTES == 32


def test_generated_secrets_are_unique() -> None:
    assert len({generate_secret() for _ in range(200)}) == 200


def test_hash_has_versioned_format_with_256_bit_salt() -> None:
    stored = hash_secret(generate_secret())
    scheme, version, salt_hex, digest_hex = stored.split("$")
    assert (scheme, version) == (SCHEME, VERSION) == ("sha256-salted", "v1")
    assert len(bytes.fromhex(salt_hex)) == SALT_BYTES == 32
    assert len(bytes.fromhex(digest_hex)) == hashlib.sha256().digest_size
    assert salt_hex == salt_hex.lower() and digest_hex == digest_hex.lower()


def test_round_trip_verifies() -> None:
    secret = generate_secret()
    assert verify_secret(secret, hash_secret(secret)) is True


@settings(max_examples=50, deadline=None)
@given(st.binary(min_size=32, max_size=32))
def test_round_trip_verifies_for_any_256_bit_secret(raw: bytes) -> None:
    secret = _secret_from_bytes(raw)
    assert verify_secret(secret, hash_secret(secret)) is True


def test_wrong_secret_does_not_verify() -> None:
    stored = hash_secret(generate_secret())
    assert verify_secret(generate_secret(), stored) is False


def test_secret_of_another_credential_does_not_verify() -> None:
    first, second = generate_secret(), generate_secret()
    assert verify_secret(second, hash_secret(first)) is False
    assert verify_secret(first, hash_secret(second)) is False


def test_same_secret_hashed_twice_uses_unique_salts() -> None:
    secret = generate_secret()
    first, second = hash_secret(secret), hash_secret(secret)
    assert first != second
    assert first.split("$")[2] != second.split("$")[2]
    assert verify_secret(secret, first) and verify_secret(secret, second)


@pytest.mark.parametrize(
    "stored",
    [
        "salted-hash",
        "service-hash",
        "test-hash",
        "",
        "sha256-salted$v1$",
        "sha256-salted$v2$" + "00" * 32 + "$" + "00" * 32,
        "sha256$v1$" + "00" * 32 + "$" + "00" * 32,
        "sha256-salted$v1$" + "00" * 16 + "$" + "00" * 32,
        "sha256-salted$v1$" + "00" * 32 + "$" + "00" * 16,
        "sha256-salted$v1$" + "ZZ" * 32 + "$" + "00" * 32,
        "sha256-salted$v1$" + "AA" * 32 + "$" + "00" * 32,
        "sha256-salted$v1$" + "00" * 32 + "$" + "00" * 32 + "$extra",
    ],
)
def test_malformed_or_placeholder_stored_hash_fails_closed(stored: str) -> None:
    assert verify_secret(generate_secret(), stored) is False


def test_tampered_digest_or_salt_does_not_verify() -> None:
    secret = generate_secret()
    scheme, version, salt_hex, digest_hex = hash_secret(secret).split("$")
    flipped_digest = digest_hex[:-1] + ("0" if digest_hex[-1] != "0" else "1")
    flipped_salt = salt_hex[:-1] + ("0" if salt_hex[-1] != "0" else "1")
    assert verify_secret(secret, "$".join((scheme, version, salt_hex, flipped_digest))) is False
    assert verify_secret(secret, "$".join((scheme, version, flipped_salt, digest_hex))) is False


@pytest.mark.parametrize(
    "candidate",
    [None, 123, b"bytes", "", "short", "x" * 43 + "y", "!" * 43],
)
def test_malformed_candidate_secret_fails_closed(candidate: object) -> None:
    assert verify_secret(candidate, hash_secret(generate_secret())) is False


def test_non_string_stored_hash_fails_closed() -> None:
    assert verify_secret(generate_secret(), None) is False
    assert verify_secret(generate_secret(), b"sha256-salted$v1$") is False


def test_non_canonical_secret_encoding_is_rejected() -> None:
    raw = bytes(31) + b"\x01"
    canonical = _secret_from_bytes(raw)
    # The final base64 character carries 2 unused bits; altering them decodes to
    # the same bytes but is a different string form.
    last = canonical[-1]
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    variant = canonical[:-1] + alphabet[alphabet.index(last) + 1]
    assert base64.urlsafe_b64decode(variant + "=") == raw
    stored = hash_secret(canonical)
    assert verify_secret(canonical, stored) is True
    assert verify_secret(variant, stored) is False
    with pytest.raises(ValueError):
        hash_secret(variant)


@pytest.mark.parametrize("weak", ["password", "", "a" * 42, "a" * 44, "!" * 43])
def test_hash_secret_refuses_values_not_produced_by_generate_secret(weak: str) -> None:
    with pytest.raises(ValueError) as error:
        hash_secret(weak)
    if weak:
        assert weak not in str(error.value)


def test_hash_secret_refuses_non_string() -> None:
    with pytest.raises(ValueError):
        hash_secret(None)  # type: ignore[arg-type]


def test_secret_never_appears_in_stored_hash() -> None:
    secret = generate_secret()
    stored = hash_secret(secret)
    assert secret not in stored
    assert base64.urlsafe_b64decode(secret + "=").hex() not in stored


def test_verification_uses_hmac_compare_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[bytes, bytes]] = []
    original = credential_secrets.hmac.compare_digest

    def spy(left: bytes, right: bytes) -> bool:
        calls.append((left, right))
        return original(left, right)

    monkeypatch.setattr(credential_secrets.hmac, "compare_digest", spy)
    secret = generate_secret()
    stored = hash_secret(secret)
    assert verify_secret(secret, stored) is True
    assert verify_secret(generate_secret(), stored) is False
    assert verify_secret(secret, "salted-hash") is False
    assert len(calls) == 3


def test_verification_source_has_no_plain_equality_on_digests() -> None:
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    verify = next(
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "verify_secret"
    )
    equality_ops = (ast.Eq, ast.NotEq)
    assert not any(
        isinstance(node, ast.Compare) and any(isinstance(op, equality_ops) for op in node.ops)
        for node in ast.walk(verify)
    )


def test_module_imports_only_stdlib() -> None:
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "base64", "binascii", "hashlib", "hmac", "secrets"}


def test_module_secrets_import_is_the_standard_library() -> None:
    assert credential_secrets.secrets.__name__ == "secrets"
    assert hasattr(credential_secrets.secrets, "token_bytes")
