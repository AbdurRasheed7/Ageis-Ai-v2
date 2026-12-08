# Proposed A2/D1 Security Decision Record — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Decision requested

Approve, amend or reject this target:

> Once a covered authority-reducing change is reported `COMMITTED` by the control plane, no covered operation relying on that change may subsequently commit a protected mutation at any participating resource.

The proposed architecture is D1: durable intent, resource barrier installation, hard authority commit, barrier finalization, and durable reconciliation.

## Security meaning

The hard control-plane commit is the reporting/contract linearization point. Barrier installation is the resource-side exclusion point and MUST precede hard commit. Barrier installation alone does not mean the authority change committed. An intent whose required barriers are not durably acknowledged remains `INTENT` and is not reported as committed.

This yields the ordering:

`barrier durable → validated acknowledgement → hard commit durable → finalization durable`

An operation that commits before the barrier may stand. An operation after barrier installation is rejected. An old authority-generation snapshot after finalization is rejected. This is conditional on complete authority keys, a complete frozen participant set, a common participant serialization point, authenticated control operations, and durable evidence.

## Scope required for any A2 claim

The broader future architecture may cover principal, credential, delegation, task, agent/tool registration, approval invalidation, policy activation and approval-authority policy. Each class requires a precise trigger-to-key mapping and affected-resource discovery rule. The proposed initial claim is narrower: one credential-revocation class and one registered mock participant, as defined in `INITIAL_A2_SCOPE_AND_SECURITY_CLAIM.md`. Until the applicable mapping and participant registry are owner-approved and independently gated, the A2 claim level is `NOT_A2`.

Uncoordinated writes, non-participants, incomplete-key attempts, unsupported adapters, stale snapshot restoration, direct privileged database edits and unauthenticated mock callers receive no A2 claim.

## Failure and availability posture

- Partial barrier installation leaves the intent pending; installed barriers remain.
- Lost acknowledgements are queried by stable transition ID; silence is never success or failure.
- A coordinator crash resumes from durable intent and participant evidence.
- A resource outage prevents `COMMITTED` until required barriers are acknowledged; no fallback commit is part of this contract.
- A control-plane outage prevents new coordination and Gateway authorization; existing barriers remain.
- In-doubt barriers never expire automatically. Release requires an approved abort path, and break-glass release voids the A2 claim for affected keys.
- No distributed atomicity is claimed; stores may disagree after failure and must expose divergence.

## Alternatives

D2 fence sweep, D3 co-located transaction and D4 lease quiescence remain documented alternatives, not selected implementations. D4 cannot be labelled A2 without a separate owner decision because it is clock-dependent.

## Claim levels

- `A2_FULL`: all gates passed, full durability attested, participant/key registry valid, no divergence/restoration suspicion.
- `A2_PROCESS_CRASH_ONLY`: same protocol, but only process-crash durability is claimed.
- `NOT_A2`: any failed gate, unsupported participant, uncoordinated write, mixed version, incomplete key set or unresolved divergence.

The current workspace is `NOT_A2`: schema v4 and the current Gateway/resource store do not implement D1.

## Blocking owner decisions

The guarantee is not claim-ready until the applicable decisions in canonical register `CANONICAL_OWNER_DECISION_REGISTER.md` are resolved, especially OD-01–OD-09, OD-15–OD-18, OD-22, OD-25 and OD-26. Approval-required operations remain outside the initial claim until OD-10–OD-14 and OD-23 are resolved; P0 approval requirements are not weakened by that exclusion.
