# Proposed Corrected Stage 3 to A2/D1 Migration Plan

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

This is an assessment and sequencing plan only. It does not authorize code, schema or migration work.

## Stage 0 — Freeze and accept the baseline candidate

1. Preserve the current live workspace unchanged.
2. Record Claude’s corrected archive hash and independently reproduced results.
3. Treat corrected source as a candidate branch, not as the live baseline.
4. Preserve F2, F3, F5, F7-ii and F10 fixes as regression requirements.
5. Record F4, F6, F8, F9, F11 and F12 as unresolved/deferred.
6. Require owner disposition of A-1 before calling the corrected candidate accepted Stage 3.

## Stage 1 — Establish the A2 contract boundary

1. Select a finite initial participant scope.
2. Select covered authority-change classes.
3. Approve key canonicalization, K(A)/K(R) completeness and tenant/resource scope.
4. Decide resource fencing epoch versus authority generation versus barrier sequence.
5. Decide direct-write/administrative-write mode and claim levels.
6. Decide durability and stale-restore semantics.

No A2 schema or source changes should begin before these decisions are recorded.

## Stage 2 — Preserve and refactor corrected components

### Preserve

- Resource CAS and atomic applied receipts.
- Invocation-token/fence binding.
- Resource clock, lease view and expiry cap behavior.
- Per-instance SQLite transaction lock and ownership checks.
- Authority-key collection as an input to the approved registry.
- Historical `OUTCOME_UNKNOWN` and no-blind-redispatch behavior.

### Refactor

- Convert helper key functions into a versioned closed registry with review gate.
- Extend fences with complete authority-key and generation context.
- Separate resource fencing epoch, authority generation and barrier sequence.
- Replace direct A-1 publication assumptions with explicit legacy/A2 protocol labels.
- Ensure coordinator-applied authority changes do not create duplicate legacy outbox records.

## Stage 3 — A2 persistence lineage

1. Start from the actual live schema v4.
2. Independently inspect candidate v5 migration and current v4 migration history.
3. Obtain owner approval for v4→v5→A2 or a combined v4→A2 path.
4. Preserve legacy v5 outbox rows as non-A2 compatibility evidence if applicable.
5. Add durable intent, key, participant, claim-level, durability and divergence records.
6. Add startup refusal for newer unsupported schema versions.
7. Test populated v4 and candidate-v5 shapes, malformed backfill, rollback and restart.

The exact physical version number remains an owner decision; a logical A2 stage or the label “v6” must not be treated as an approved physical schema.

## Stage 4 — Resource barrier interface

Add, under the approved participant contract:

- `begin_revocation`;
- `finish_revocation`;
- `abort_revocation` with tombstones;
- `revocation_status`;
- unresolved/orphan enumeration;
- authenticated coordinator calls;
- barrier/mutation serialization;
- resource sequence witnesses;
- barrier-aware mutation rejection and receipt evidence.

The existing A-1 generation publication can be reused as part of finalization only if its semantics are explicitly aligned with the approved generation model.

## Stage 5 — Coordinator and hard commit

1. T0 records durable intent and freezes P(R)/K(R).
2. Coordinator installs barriers at every participant.
3. T1 records only validated durable acknowledgements.
4. T2 applies the authority change and intent `COMMITTED` in one control-plane transaction.
5. Finish occurs only after a fresh durable T2 read.
6. T3 records all finalization acknowledgements.
7. Abort is allowed only before T2 and only through durable T4/T5.
8. Ambiguous outcomes remain in-doubt; no timeout releases a barrier.

## Stage 6 — Gateway integration

1. Add participant registry/readiness validation before fence registration.
2. Require complete authority keys before an A2-covered fence.
3. Soft-block new claims and final validation for non-terminal covering intents.
4. Preserve snapshot-before-final-validation ordering where it remains useful.
5. Map barrier rejection to definitive non-execution only when participant evidence proves it.
6. Preserve existing idempotency, receipt binding and unknown-outcome behavior.

## Stage 7 — Recovery and evidence

- Implement a restartable resolver keyed by transition ID.
- Reconcile lost begin/finish/abort acknowledgements.
- Preserve barriers on resource/control-plane outage.
- Detect orphan barriers and unsafe divergence.
- Add claim-level and durability-profile status.
- Add transition audit events only through approved audit-catalog changes.
- Keep A-1 outbox rows as legacy/non-A2 records until governed migration/finalization is complete.

## Stage 8 — Approval integration

Approval-security work is separate unless the owner includes approval-required actions in initial A2 scope. If included, implement authenticated identity derivation, approval-time evidence, assurance ordering, tenant/environment checks, atomic approval/action/audit transitions and current Gateway revalidation before accepting approval-inclusive A2.

## Stage 9 — Verification gates

1. Unit/state-machine tests.
2. Resource/control-plane integration tests.
3. Barrier and mutation sequence witnesses.
4. Multiprocess tests.
5. Process termination/restart tests.
6. Migration and newer-schema refusal tests.
7. Real-adapter conformance tests.
8. Durability configuration/attestation checks.
9. Independent security review.

## Compatibility requirements

- No duplicate resource mutation from A-1 receipt/fence reuse.
- Existing same-key attempts remain same-attempt responses.
- Existing `OUTCOME_UNKNOWN` is not rewritten by migration or coordinator retry.
- Historical/unverified attempts remain non-claimable.
- Existing resource CAS and invocation receipt bindings remain enforced.
- Legacy direct writes are never silently upgraded to A2.
