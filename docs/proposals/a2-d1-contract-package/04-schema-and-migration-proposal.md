# Proposed A2/D1 Schema and Migration Proposal

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Compatibility baseline

The archived candidate material calls its authority-outbox state physical schema v5. The current workspace inspected for this handover reports `SCHEMA_VERSION = 4` in `src/aegisai/storage/sqlite.py`. This package therefore defines logical A2 additions rather than authorizing a physical version. The owner must approve physical numbering under OD-15 and logical-to-physical lineage under OD-26 before implementation.

## 2. Control-plane logical additions

### `revocation_intents`

`revocation_id` primary key; protocol; state; row version; requested actor/key; immutable change specification and hash; change result; abort reason/actor; claim level; durability profile; registry version; timestamps for evidence only; resolver attempt/error bookkeeping.

States: `INTENT`, `PREPARED`, `COMMITTED`, `FINALIZED`, `ABORTING`, `ABORTED`. Unique `(requested_by, request_key)`. State changes use CAS.

### `revocation_intent_keys`

`(revocation_id, authority_key)` primary key with authority-key index. Keys are validated at T0 and immutable.

### `revocation_participants`

`(revocation_id, participant_id)` primary key; participant state, barrier sequence, finish sequence, acknowledgement evidence and registry version. Participant set is frozen at T0.

### `a2_config` and participant registry

Stored enforcement mode, registry version, readiness/gate result, durability profile and configuration evidence. Process configuration must match the stored mode.

### Legacy outbox

Any existing authority-revocation outbox remains read-only compatibility evidence. Legacy rows are labelled `LEGACY_COMMIT_THEN_PUBLISH` and never A2 evidence. A coordinator-applied change must not produce a duplicate legacy record.

## 3. Resource-store logical additions

- `authority_barriers(authority_key, revocation_id, participant_id, intent_seq, seq, state)`.
- `revocation_decisions(revocation_id, state, keys, intent_seq, seq, finish_seq, tombstone/evidence)`.
- Resource sequence counter and sequence columns on barrier, decision and receipt evidence.
- Fence fields for complete authority key set, authority generation snapshot, participant identity and operation binding.

The current mock has no versioned migration framework; additive creation/alteration is only a proposal. Production adapters require their own migration and conformance evidence.

## 4. Transaction mapping

| Transition | Atomic writes |
|---|---|
| T0 | intent, keys, participants, intent audit |
| T1 | intent CAS, participant PREPARED evidence, prepared audit |
| T2 | intent CAS, authority CAS, change result, committed audit |
| T3 | intent CAS, participant FINALIZED evidence, finalized audit |
| T4 | intent CAS to ABORTING, reason/actor, abort-decision audit |
| T5 | intent CAS, participant ABORTED/tombstones, aborted audit |

Resource begin/finish/abort and protected mutation/receipt each use the participant’s authoritative transaction. There is no cross-database transaction.

## 5. Migration readiness

Before A2 claim enablement:

1. Backup and verify the audit chain.
2. Migrate every legacy shape in a transaction.
3. Confirm no active fence has an empty key set.
4. Label committed/unpublished and published legacy outbox rows non-A2.
5. Preserve `HISTORICAL_UNVERIFIED` attempts unchanged and non-claimable.
6. Verify participant registry, resolver, durability profile and gate result.
7. Refuse older code against a newer database; mixed-version operation cannot claim A2.

Rollback means restore plus orphan/barrier reconciliation, not a simple down-migration. A restored stale snapshot voids A2 until both stores are reconciled.

## 6. Compatibility risks

Schema-number mismatch with the current workspace; direct SQL in existing tests; authority-changing repository hooks that would duplicate legacy outbox rows; empty-key historical fences; lack of approval evidence fields; and absence of authenticated coordinator/participant identity. These are implementation dependencies, not resolved by this proposal.
