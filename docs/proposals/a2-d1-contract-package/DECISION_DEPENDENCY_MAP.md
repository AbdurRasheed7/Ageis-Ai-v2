# Proposed Canonical A2/D1 Decision Dependency Map

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

This map uses the 27 identifiers in `CANONICAL_OWNER_DECISION_REGISTER.md`. It records dependency order only; it does not select an owner option.

## Decision sequence

1. **Claim and ordering:** OD-01 and OD-02 define hard commit and unavailable-participant behavior.
2. **Initial authority scope:** OD-03 selects the covered credential-revocation class and its trigger-to-key mapping.
3. **Participant completeness:** OD-07 defines the finite registry, versioning, lifecycle and T0 freeze.
4. **Write control:** OD-04 and OD-06 define coordinator-only enforcement and the capability/facade/database control mechanism.
5. **Ordering values:** OD-05 defines fencing epoch, authority generation and barrier sequence; OD-08 defines idempotent T2 results.
6. **Key registry:** OD-09 closes canonical key encoding and completeness.
7. **Initial operational claim:** OD-15, OD-16, OD-17, OD-18, OD-22, OD-25 and OD-26 define physical baseline, durability, release governance, resolver ownership, evidence, restore and logical migration lineage.
8. **Excluded approval scope:** OD-10–OD-14 and OD-23 remain explicit exclusions until approval security is separately resolved. P0 approval requirements continue to apply.
9. **Future scope:** OD-19, OD-20, OD-21 and OD-24 govern status replay, delegation, legacy rows and multi-resource expansion.
10. **A-1 disposition:** OD-27 records whether A-1 is retained only as provisional/legacy evidence or separately governed as a weaker capability; it never changes the D1 claim without a new review.
11. **Only after the applicable decisions and evidence are recorded may the owner consider implementation authorization.**

## Dependency graph

```text
OD-01 ─> OD-02 ─> OD-03 ─> OD-07 ─> OD-04 ─> OD-06
                  │          │          │
                  │          │          └─> Direct-write mode
                  │          └─> Frozen participant registry
                  └─> OD-09 ─> Complete K(A)/K(R)

OD-05 ─> Fence / authority generation / barrier contract
OD-08 ─> Idempotency and status semantics

OD-15 ─> OD-26 ─> Logical-to-physical migration plan
OD-16 ─> OD-25 ─> Restore/readiness claim
OD-17 ─> OD-18 ─> Recovery governance
OD-22 ─> Evidence and audit claim

OD-10 ─> OD-11 ─> OD-12 ─> OD-13 ─> OD-14 ─> OD-23 ─> Approval contract

OD-19 / OD-20 / OD-21 / OD-24 ─> Future or explicitly excluded scope
OD-27 ─> A-1 disposition / compatibility boundary
```

## Critical consistency rules

- The one-participant MVP proves membership through exact versioned registry lookup and T0 freeze; it does not claim arbitrary tenant-wide enumeration.
- `OD-04` is direct-write policy, `OD-06` is its enforcement mechanism, and `OD-07` is participant completeness.
- `OD-15` is physical schema numbering; `OD-26` is logical additions, backfill and lineage.
- Approval-required operations are excluded from the initial A2 claim and remain governed by frozen P0 requirements.
- Unregistered, unsupported, stale-restored or incompletely evidenced operations are `NOT_A2`.
