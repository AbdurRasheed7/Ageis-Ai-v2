# Proposed Implementation-Impact Work Breakdown — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Retain

- Frozen P0 and accepted Stage 2 complete-envelope audit hashing.
- Trusted Gateway as the only AegisAI execution path.
- Existing single-use decision/idempotency/`OUTCOME_UNKNOWN` semantics where they remain contract-compatible.
- Resource CAS, atomic mutation-plus-receipt and current receipt binding as foundations, subject to D1 extensions.
- Existing identity/policy/registration/delegation models where owner-approved evidence/lifecycle additions are applied.

## Modify

| Component | Impact | Blocking dependency |
|---|---|---|
| `domain/entities.py`/state machines | intent, participant, barrier, approval evidence and lifecycle fields | OD-08, OD-10, OD-14 |
| `domain/authority_keys.py` | canonical registry, encoding, version and gate | OD-03, OD-07, OD-09 |
| `storage/ports.py`/`sqlite.py` | intent CAS, coordinator capability, participant registry, approval transaction, migration | OD-04, OD-06, OD-07, OD-13, OD-15, OD-26 |
| `enforcement/gateway.py` | K(A), participant lookup, soft block, claim-level mapping | OD-03–OD-07, OD-09 |
| `enforcement/document_store.py` | barrier begin/finish/abort, sequence witness, authority-generation binding | OD-05, OD-07 |
| approval application/API | authenticated approve/deny use case and evidence | OD-10–OD-14, OD-23 |
| audit catalog/status | A2 transition, divergence, approval events and claim levels | OD-18, OD-22 |

## New components

- Durable `RevocationCoordinator` and restartable resolver.
- Versioned participant registry and authenticated participant client.
- Authority-key coverage and readiness gate.
- A2 status/reconciliation/orphan/divergence service.
- Authenticated approval-decision application boundary.
- Migration/readiness validator and operational runbook.

## Recommended order

1. Record owner decisions and approve the contract package.
2. Freeze key/participant/authority scope and approval evidence semantics.
3. Define adapter authentication and barrier/receipt conformance contract.
4. Resolve physical migration lineage from current v4 and archive v5.
5. Implement participant barrier state machine and mutation admission.
6. Implement coordinator T0–T5 and resolver.
7. Add Gateway soft blocks and key/participant readiness checks.
8. Implement authenticated approval decision transaction.
9. Add audit/status/reconciliation and governed break-glass behavior.
10. Run unit, integration, multiprocess, crash/restart, migration and adapter conformance tests; then conduct independent review.

## Regression/compatibility risks

- The current workspace is v4 while archived candidate material is v5; copying candidate assumptions would create a false migration lineage.
- R2’s epoch supersession conflicts with the final clarification’s independent active-token semantics.
- Existing raw SQL test mutations are unsupported under proposed ENFORCE mode.
- Current mock methods are callable by any object holding the reference and do not authenticate coordinator calls.
- Barrier installation can intentionally reduce availability and cause failed attempts if a transition later aborts.
- Tenant-wide policy changes can over-block or under-cover unless participant scope is explicit.
- Approval evidence additions can leave legacy approvals historically valid but execution-ineligible.
- New audit events may require a separate decision because mandatory audit behavior is frozen.

No work package is implementation authorization. Shared files require one designated implementation owner before Gate 5.
