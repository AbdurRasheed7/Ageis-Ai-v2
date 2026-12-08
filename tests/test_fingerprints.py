from __future__ import annotations

import math
import unicodedata
from typing import Any

import pytest
from hypothesis import given, strategies as st

from aegisai.domain.fingerprints import action_fingerprint, canonical_json_bytes
from aegisai.domain.value_objects import CanonicalAction, ResourceIdentity, ResourcePrecondition


def make_action(arguments: dict[str, Any]) -> CanonicalAction:
    return CanonicalAction(
        subject_principal_id="human-1",
        tenant_id="tenant-1",
        environment="sandbox",
        task_id="task-1",
        agent_registration_version_id="agent-v1",
        tool_operation_registration_version_id="tool-op-v1",
        operation="update_record",
        resource=ResourceIdentity(kind="mock-record", canonical_id="record-1"),
        arguments=arguments,
    )


@given(st.dictionaries(st.text(min_size=1, max_size=8), st.integers(), max_size=5))
def test_mapping_order_does_not_change_action_fingerprint(arguments: dict[str, int]) -> None:
    reversed_arguments = dict(reversed(list(arguments.items())))
    assert action_fingerprint(make_action(arguments)) == action_fingerprint(
        make_action(reversed_arguments)
    )


def test_security_relevant_argument_change_changes_fingerprint() -> None:
    original = make_action({"amount": 10})
    changed = make_action({"amount": 11})
    assert action_fingerprint(original) != action_fingerprint(changed)


def test_resource_identity_change_changes_fingerprint() -> None:
    original = make_action({"amount": 10})
    changed = original.model_copy(
        update={"resource": ResourceIdentity(kind="mock-record", canonical_id="record-2")}
    )
    assert action_fingerprint(original) != action_fingerprint(changed)


def test_non_finite_numbers_are_rejected() -> None:
    with pytest.raises(ValueError, match="NaN and infinity"):
        canonical_json_bytes({"value": math.inf})


def test_unknown_object_types_are_rejected() -> None:
    with pytest.raises(TypeError, match="unsupported canonical value type"):
        canonical_json_bytes({"value": object()})


def test_unicode_equivalent_strings_have_the_same_canonical_bytes() -> None:
    composed = "caf\N{LATIN SMALL LETTER E WITH ACUTE}"
    decomposed = unicodedata.normalize("NFD", composed)
    assert canonical_json_bytes(composed) == canonical_json_bytes(decomposed)


def test_set_semantics_are_order_independent() -> None:
    assert canonical_json_bytes(frozenset({"a", "b"})) == canonical_json_bytes(
        frozenset({"b", "a"})
    )


def test_non_string_mapping_keys_are_rejected_instead_of_coerced() -> None:
    with pytest.raises(TypeError, match="mapping keys must be strings"):
        canonical_json_bytes({1: "one"})


def test_normalized_duplicate_mapping_keys_are_rejected() -> None:
    decomposed = unicodedata.normalize("NFD", "é")
    composed = unicodedata.normalize("NFC", "é")
    with pytest.raises(ValueError, match="duplicate normalized keys"):
        canonical_json_bytes({decomposed: 1, composed: 2})


def test_resource_identity_rejects_wildcard_and_surrounding_whitespace() -> None:
    with pytest.raises(ValueError, match="wildcard"):
        ResourceIdentity(kind="record", canonical_id="record-*")
    with pytest.raises(ValueError, match="surrounding whitespace"):
        ResourceIdentity(kind=" record", canonical_id="record-1")


@pytest.mark.parametrize("character", ("*", "?", "[", "]", "{", "}"))
def test_resource_identity_rejects_each_wildcard_in_kind_and_generic_identity(
    character: str,
) -> None:
    with pytest.raises(ValueError, match="wildcard"):
        ResourceIdentity(kind=f"record{character}", canonical_id="record-1")
    with pytest.raises(ValueError, match="wildcard|non-structural"):
        ResourceIdentity(kind="record", canonical_id=f"record{character}1")


@pytest.mark.parametrize(
    "character",
    ("\x00", "\u007f", "\u200b", "\u2028", "\u2029", "\u00a0"),
)
def test_resource_identity_rejects_prohibited_unicode_categories(character: str) -> None:
    with pytest.raises(ValueError, match="non-printing"):
        ResourceIdentity(kind="record", canonical_id=f"record{character}1")


def test_resource_identity_nfc_normalizes_but_preserves_case_and_opaque_encoding() -> None:
    composed = ResourceIdentity(kind="record", canonical_id="caf\N{LATIN SMALL LETTER E WITH ACUTE}")
    decomposed = ResourceIdentity(kind="record", canonical_id="cafe\N{COMBINING ACUTE ACCENT}")
    assert composed == decomposed
    assert ResourceIdentity(kind="record", canonical_id="Record-1").canonical_id == "Record-1"

    encoded = ResourceIdentity(kind="record", canonical_id="record%2F1")
    slash = ResourceIdentity(kind="record", canonical_id="record/1")
    assert encoded.canonical_id == "record%2F1"
    assert encoded != slash
    assert action_fingerprint(make_action({}).model_copy(update={"resource": encoded})) != action_fingerprint(
        make_action({}).model_copy(update={"resource": slash})
    )


def test_declared_intent_is_not_binding_by_default_but_can_be_bound_explicitly() -> None:
    without_intent = make_action({"amount": 10}).model_copy(update={"declared_intent": None})
    with_intent = make_action({"amount": 10}).model_copy(
        update={"declared_intent": "same operation, different wording"}
    )
    assert action_fingerprint(without_intent) == action_fingerprint(with_intent)
    assert action_fingerprint(without_intent, include_declared_intent=True) != action_fingerprint(
        with_intent, include_declared_intent=True
    )


def test_resource_precondition_change_changes_action_fingerprint() -> None:
    first = make_action({"amount": 10}).model_copy(
        update={
            "resource_preconditions": (
                ResourcePrecondition(kind="VERSION", expected_value="3"),
            )
        }
    )
    second = first.model_copy(
        update={
            "resource_preconditions": (
                ResourcePrecondition(kind="VERSION", expected_value="4"),
            )
        }
    )
    assert action_fingerprint(first) != action_fingerprint(second)
