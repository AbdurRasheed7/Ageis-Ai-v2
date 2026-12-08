# Stage 2 Audit-Chain Verifier

The SQLite audit repository exposes a read-only `verify_chain()` operation.
It does not change rows or repair a chain.

Verification processes all audit rows in durable-sequence order and checks:

- global durable sequence continuity beginning at 1;
- parseable, structurally valid event data;
- `event_hash == audit_event_hash(complete_persisted_event_envelope)`;
- each stream's `previous_event_hash` against the preceding event in that
  stream.

The protected envelope contains `event_id`, `stream_id`, `event_type`, actor and
subject identifiers, `occurred_at`, assigned `durable_sequence`,
`previous_event_hash`, and `payload`. It excludes only `event_hash` itself.
Fields are serialized with the existing deterministic canonical JSON rules
(NFC strings, recursively sorted object keys, deterministic UTF-8, and no
insignificant whitespace). The hash-domain-separation prefix used as hash
input is `aegisai-audit-event:v2:`. The stored v2 hash format is
`audit-event:v2:sha256:<64 lowercase hexadecimal characters>`.

An empty chain returns `VALID` with `checked_events=0`. This means that no
stored rows contradicted the verifier; it does not mean that historical
evidence exists or that the evidence store is complete.

The structured result reports these statuses:

- `VALID`: all stored events passed;
- `LEGACY_FORMAT_UNVERIFIED`: a recognized legacy payload-only hash matches its
  payload, but cannot authenticate event metadata; the stream is not fully
  verified;
- `EVENT_HASH_MISMATCH`: a supported hash does not match its protected content;
- `BROKEN_PREVIOUS_LINK`: a stream link differs from the preceding event hash;
- `SEQUENCE_GAP`: durable sequence is missing, duplicated, or out of order;
- `MALFORMED_DATA`: event JSON or required event fields cannot be parsed;
- `MALFORMED_HASH`: a recognized v2 or legacy hash prefix has an invalid digest;
- `UNSUPPORTED_FORMAT`: the hash does not use a supported v2 or legacy format.

New events are written in the versioned complete-envelope format. Existing
payload-only rows are preserved and readable, but are deliberately not reported
as fully verified; no historical row is rewritten and no schema migration is
used. A legacy payload hash whose payload no longer matches returns
`EVENT_HASH_MISMATCH`; a valid legacy payload hash returns
`LEGACY_FORMAT_UNVERIFIED`.

When a v2 event follows a legacy event in the same stream, the writer uses the
legacy event's stored hash as the v2 `previous_event_hash`. This linkage is
deterministic, but verification returns `LEGACY_FORMAT_UNVERIFIED` at the
legacy event and never reports the mixed history as fully verified.

The frozen P0 audit claim is unchanged: SQLite provides internal tamper
evidence only. This format clarification does not provide protection against
an attacker who rewrites the complete database and recomputes hashes and
links.
