from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from collections.abc import Mapping, Sequence, Set
from datetime import date, datetime, time
from typing import Any

from .value_objects import CanonicalAction, DomainModel


FINGERPRINT_VERSION = 1
_ACTION_PREFIX = "aegisai-action-fingerprint:v1:"
_CONTENT_PREFIX = "aegisai-content:v1:"
_REQUEST_PREFIX = "aegisai-evaluation-request:v1:"
_AUDIT_EVENT_PREFIX = "aegisai-audit-event:v2:"
AUDIT_EVENT_HASH_FORMAT_PREFIX = "audit-event:v2:"


def _normalize(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("NaN and infinity are not valid canonical values")
        return value
    if isinstance(value, Mapping):
        normalized_items: list[tuple[str, Any]] = []
        seen_keys: set[str] = set()
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical mapping keys must be strings")
            normalized_key = unicodedata.normalize("NFC", key)
            if normalized_key in seen_keys:
                raise ValueError("canonical mapping contains duplicate normalized keys")
            seen_keys.add(normalized_key)
            normalized_items.append((normalized_key, _normalize(item)))
        return dict(sorted(normalized_items, key=lambda item: item[0]))
    if isinstance(value, Set) and not isinstance(value, (str, bytes, bytearray)):
        normalized_items = [_normalize(item) for item in value]
        return sorted(normalized_items, key=canonical_json_bytes)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        return [_normalize(item) for item in value]
    if isinstance(value, DomainModel):
        return _normalize(value.model_dump(mode="python", exclude_none=True))
    if value is None or isinstance(value, (bool, int)):
        return value
    raise TypeError(f"unsupported canonical value type: {type(value).__name__}")


def canonical_json_bytes(value: Any) -> bytes:
    normalized = _normalize(value)
    return json.dumps(
        normalized,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def sha256_prefixed(prefix: str, value: Any) -> str:
    digest = hashlib.sha256(prefix.encode("ascii") + canonical_json_bytes(value)).hexdigest()
    return f"sha256:{digest}"


def content_hash(value: Any) -> str:
    return sha256_prefixed(_CONTENT_PREFIX, value)


def evaluation_request_hash(value: Any) -> str:
    return sha256_prefixed(_REQUEST_PREFIX, value)


def audit_event_hash(
    *,
    event_id: str,
    stream_id: str,
    event_type: str,
    actor_principal_id: str | None,
    subject_principal_id: str | None,
    occurred_at: datetime,
    durable_sequence: int,
    previous_event_hash: str | None,
    payload: dict[str, object],
) -> str:
    """Hash the complete persisted audit envelope except its own hash."""
    return AUDIT_EVENT_HASH_FORMAT_PREFIX + sha256_prefixed(
        _AUDIT_EVENT_PREFIX,
        {
            "event_id": event_id,
            "stream_id": stream_id,
            "event_type": event_type,
            "actor_principal_id": actor_principal_id,
            "subject_principal_id": subject_principal_id,
            "occurred_at": occurred_at,
            "durable_sequence": durable_sequence,
            "previous_event_hash": previous_event_hash,
            "payload": payload,
        },
    )


def action_fingerprint(
    action: CanonicalAction, *, include_declared_intent: bool = False
) -> str:
    fingerprint_action = action
    if not include_declared_intent and action.declared_intent is not None:
        fingerprint_action = action.model_copy(update={"declared_intent": None})
    return sha256_prefixed(_ACTION_PREFIX, fingerprint_action)
