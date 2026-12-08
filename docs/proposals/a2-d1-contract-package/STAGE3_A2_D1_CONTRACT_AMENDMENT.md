# Proposed Stage 3 A2/D1 Contract Amendment — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

This amendment supplements proposed Stage 3 R1/R2 and completes the supplied A2 Rev2 draft. It does not amend frozen P0. If approved, it must explicitly supersede conflicting proposed epoch and receipt clauses.

## 1. Core protocol

The coordinator executes the following durable protocol for one immutable change specification:

1. **T0 `INTENT`:** persist transition ID, requested authority change, K(R), registry version, frozen participant set P(R), claim/durability level and audit event.
2. **Participant begin:** each participant durably installs barriers for K(R), assigns a participant sequence, and returns an authenticated, validated acknowledgement.
3. **T1 `PREPARED`:** persist every validated participant acknowledgement and audit event. Missing/invalid acknowledgements leave `INTENT`.
4. **T2 `COMMITTED`:** in one control-plane transaction, CAS the intent and apply the authority change only if every participant is durably prepared and the original change preconditions still hold.
5. **Participant finish:** after a fresh read establishes `COMMITTED`, each participant increments affected authority generations and removes only this transition’s barriers atomically.
6. **T3 `FINALIZED`:** persist all finish acknowledgements and audit event.

Abort is only `INTENT/PREPARED → ABORTING` by an authorized action or failed T2 precondition, followed by participant abort/tombstone and `ABORTED`. Abort is forbidden after T2. A participant tombstone prevents a delayed begin from recreating a cancelled barrier.

## 2. Resource-side enforcement

Within the same participant serialization boundary as mutation, the resource validates: resource/participant identity, attempt and worker, invocation token/fence binding, fencing epoch, lease, complete K(A), authority-generation snapshot, barrier intersection, operation, expected version and content hash. A barrier intersection returns a durable definitive rejection and cannot mutate. Mutation and applied receipt, and rejection and rejection evidence, commit together.

The resource-side fencing epoch and the control-plane authority generation are distinct:

- **Fencing epoch:** resource-local ordering/supersession identifier for execution fences.
- **Authority generation:** per-authority-key validity generation advanced by finalization.
- **Barrier sequence:** ordering witness for a specific transition at a participant.

The contract does not select whether recovery advances a global epoch or revokes only one token. That conflict between R2 and the clarification is OD-05 and blocks implementation.

## 3. Participant discovery and membership

P(R) is frozen at T0 from a versioned participant registry. Each participant record identifies resource scope, tenant/environment, adapter capability, authentication identity, durability profile and lifecycle state. `DRAINING` accepts no new claims but remains in active transitions; removal cannot silently remove a participant from P(R); registration during a transition is not included unless a new owner-approved transition includes it.

The package does **not** yet define how a tenant-wide policy change enumerates every affected resource or how an unregistered resource is discovered. Therefore no A2 claim may be made for a scope whose participant set cannot be proven complete. This is a security blocker, not a documentation detail.

## 4. Gateway interaction

The Gateway rejects new claims and final validation when a non-terminal intent covers any K(A). It verifies participant registration and complete keys before fence registration. The Gateway never installs/finalizes/aborts barriers. These soft blocks reduce exposure while a participant is unavailable; the resource barrier, not the soft block, is the load-bearing stale-worker control.

## 5. Recovery and divergence

Recovery is idempotent and stable-ID based. It re-reads intent and participant evidence before acting. It never redispatches a protected mutation. It classifies unavailable, orphan, invalid, consistent and unsafe-divergence states. A participant that is finalized while the control plane cannot establish T2 is `DIVERGED_UNSAFE`; it sets `A2_VOID` and requires governed resolution. A barrier is never released merely because a coordinator timed out or restarted.

## 6. Direct writes and administrative changes

In proposed `ENFORCE`, all covered authority-reducing writes must enter through a coordinator capability. `OBSERVE` labels unsupported writes non-A2; `OFF` makes no A2 claim. File permissions and repository routing are assumptions, not protection against a privileged database editor. The exact capability/triggers/facade mechanism is unresolved.

## 7. Evidence and status

Mutation receipt, definitive rejection evidence, begin/finish/abort acknowledgement and control-plane audit event are distinct evidence types. Status must expose state, protocol, claim level, durability profile, participant evidence, divergence/A2-void flags and reason. “Published” and “complete” are not protocol states.

## 8. Contract blockers

No implementation may start until participant-set completeness, authority-trigger mapping, epoch semantics, direct-write semantics, approval lifecycle, migration numbering and durability claim level are approved. The current code implements none of this amendment.
