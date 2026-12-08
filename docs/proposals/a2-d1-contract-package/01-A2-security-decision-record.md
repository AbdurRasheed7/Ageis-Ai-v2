# Proposed A2 Security Decision Record — D1 Resource Barrier + Durable Coordinator

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Decision requested

Approve or amend the following architectural decision:

> **A2:** Once a covered authority-reducing change is durably hard-committed in the control plane, an operation relying on that revoked authority must not subsequently mutate a participating protected resource.

> **D1:** Establish a durable resource barrier before the hard authority commit, retain the barrier through finalization, and coordinate the transition with a durable coordinator and idempotent resolver.

A2 is an architectural target approved for drafting. Every operational clause in this record remains proposed until separately approved.

## Rationale

The current Gateway performs final control-plane validation before calling the resource. A policy, credential, delegation, registration, task, approval authority or related fact can change after that read and before resource mutation. A second Gateway check only moves the race. Resource fencing currently protects lease, token, epoch and CAS properties; it does not receive current control-plane revocation state and therefore does not solve authority revocation.

D1 orders the events at the resource:

`Barrier durable → acknowledgment → control-plane hard commit → resource finalization`

The barrier and resource mutation share the participant’s authoritative serialization boundary. A mutation that wins before barrier installation may stand. A mutation after barrier installation is rejected. A mutation after finalization with an old authority-generation snapshot is rejected.

## Proposed decision boundaries

1. Covered authority changes: principal, credential, delegation, task, agent/tool registration, approval, policy activation and approval-authority policy, subject to the scope register.
2. A2 applies only to registered participants and covered attempts with a complete authority-key set.
3. A resource-unavailable transition remains pending; it is not reported committed.
4. Barriers never expire automatically and are not released by timeout.
5. The coordinator orders independent durable transactions; it does not provide distributed atomicity.
6. Direct repository/database writes are either blocked in `ENFORCE` mode or explicitly labelled non-A2 in an owner-approved migration mode.
7. Mandatory evidence failure blocks or preserves in-doubt status; it never becomes a successful authorization.

## Claim levels

- `A2_FULL`: enforcement enabled, key/participant gates passed, all required stores meet the approved full-durability profile, and no restoration/divergence condition exists.
- `A2_PROCESS_CRASH_ONLY`: the protocol is claimed only against process crash; OS crash and power-loss guarantees are excluded.
- `NOT_A2`: observe/off mode, incomplete keys, unsupported participant, uncoordinated write, mixed-version deployment, unresolved divergence, or failed readiness gate.

The current workspace cannot claim either A2 level: it has no D1 implementation and its control-plane schema is v4 with no A2 durability configuration.

## Alternatives considered

- **D2 fence sweep:** viable alternative requiring a durable per-attempt authority-key index and separate revoke-by-authority operation. Not selected for this package.
- **D3 co-located transaction:** exact only for resources in one transaction domain; conflicts with the accepted separate control-plane/resource boundary as a general design.
- **D4 lease quiescence:** time-based and weaker; may be considered only as an explicitly labelled non-A2 fallback after owner approval.

## Required owner approvals

See `CANONICAL_OWNER_DECISION_REGISTER.md`, especially the applicable initial-scope decisions OD-01–OD-09, OD-15–OD-18, OD-22, OD-25 and OD-26. Approval of D1 alone does not approve the detailed state machine, authority scope, participant model, durability profile, approval workflow, or migration.
