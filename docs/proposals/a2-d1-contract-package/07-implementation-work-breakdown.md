# Proposed Implementation-Impact Work Breakdown

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Retain

- Frozen P0 and accepted Stage 2 audit-chain behavior.
- Existing Gateway request shape, trusted derivation of action context, single-use decision consumption and no blind retry rule.
- Existing resource CAS, mutation-plus-receipt transaction, receipt binding, lease/clock fail-closed behavior and historical-record protection, subject to D1 conformance review.
- Existing identity, policy, registration, delegation and approval models where the owner approves evidence/lifecycle extensions.
- Existing audit envelope and hash-chain implementation; add event types only through an approved catalog decision.

## Modify

| Area | Required change | Dependencies |
|---|---|---|
| `domain/authority_keys.py` | New canonical key registry and versioning | OD-03, OD-09 |
| `domain/entities.py` | Transition intent, participant, barrier/approval evidence models | 02/03/04 approval |
| `domain/state_machines.py` | Intent state machine and approved approval invalidation/denial transitions | OD-08, OD-10 |
| `storage/ports.py`, `storage/sqlite.py` | logical A2 persistence, CAS, coordinator capability and migration | OD-04, OD-06, OD-15, OD-26 |
| `enforcement/gateway.py` | K(A) creation, participant lookup, soft blocks, D1 result mapping | 02a, resource contract |
| `enforcement/document_store.py` | Begin/finish/abort barriers, sequence witnesses, key/generation validation | OD-05, participant contract |
| approval application/API boundary | Authenticated approve/deny workflow and transaction coordination | OD-10–OD-14, OD-23 |
| audit catalog | Transition and approval evidence events | OD-22 |
| deployment/readiness | durability profile, registry, resolver, restore and mode gate | OD-16–OD-18, OD-25 |

## New components

- `RevocationCoordinator` and restartable resolver.
- Participant registry and authenticated participant client boundary.
- Durable transition intent repository.
- Authority-key coverage/review gate.
- Approval decision application use case and authenticated endpoint.
- A2 status/reconciliation and orphan/divergence handling.
- Migration/readiness validator and operational runbook.

## Work packages and order

0. Owner decisions and contract approval; no code before this gate.
1. Freeze authority-key registry, participant scope and approval evidence semantics.
2. Define resource barrier/sequence/receipt contract and authenticated adapter interface.
3. Add logical schema/migration on a confirmed physical version path; migrate legacy records and add newer-schema fail-fast guard.
4. Implement participant barrier state machine and mutation admission checks.
5. Implement coordinator T0–T5 and idempotent resolver.
6. Add Gateway soft block and complete-key/participant checks.
7. Implement authenticated approval decision workflow and one-transaction approval/action/audit transition.
8. Add audit/status/reconciliation, in-doubt governance and readiness gates.
9. Run focused, mutation, migration, multiprocess and crash tests; then independent security review.

## Regression and compatibility risks

- Current workspace schema v4 versus archived candidate v5 may cause incorrect migration assumptions.
- Existing raw-SQL tests are incompatible with ENFORCE semantics and must be classified or converted.
- Existing `MockDocumentStore` methods are callable by any object reference; production authentication cannot be inferred from the mock.
- New barriers can intentionally reduce availability and create spurious failed attempts when a revocation later aborts.
- Overbroad policy/tenant keys can block unrelated operations; scope precision is security-critical.
- Approval evidence additions can invalidate legacy approved rows; migration policy must distinguish historical fact from current execution eligibility.
- New audit events touch frozen audit catalog decisions.
- Separate SQLite transaction domains prevent any claim of distributed atomicity.

## Explicit implementation gate

This breakdown is sequencing only. Implementation requires Gate 0 through Gate 5 in the package index/traceability report, including owner approval of all relevant OD entries and an explicit implementation authorization.
