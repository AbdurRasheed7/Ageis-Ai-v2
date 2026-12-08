# AegisAI v2 — A2/D1 Pre-Approval Package Index

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**  
**Audit status:** Independent pre-approval audit completed; package is **not ready for implementation authorization**.

## Canonical review files

The uppercase files in this directory are the audit-canonical proposal set. The earlier lowercase files are retained as a historical drafting snapshot and must not be used to resolve conflicts silently.

1. `A2_SECURITY_DECISION_RECORD.md`
2. `STAGE3_A2_D1_CONTRACT_AMENDMENT.md`
3. `AUTHORITY_KEY_REGISTRY_AND_REVIEW_GATE.md`
4. `APPROVAL_SECURITY_CONTRACT.md`
5. `SCHEMA_AND_MIGRATION_PROPOSAL.md`
6. `ACCEPTANCE_CRITERIA_AND_TEST_MATRIX.md`
7. `CANONICAL_OWNER_DECISION_REGISTER.md`
8. `IMPLEMENTATION_WORK_BREAKDOWN.md`
9. `TRACEABILITY_AND_FINDING_DISPOSITION.md`
10. `EVIDENCE_AND_DOCUMENT_PRECEDENCE.md`
11. `INDEPENDENT_PREAPPROVAL_AUDIT.md`

Canonical owner decision and final reconciliation files:

12. `FINAL_OWNER_DECISION_GUIDE.md`
13. `INITIAL_A2_SCOPE_AND_SECURITY_CLAIM.md`
14. `FINAL_CONTRACT_CONSISTENCY_REPORT.md`

Owner-decision addenda:

15. `OWNER_DECISION_GUIDE.md`
16. `A2_MINIMUM_VIABLE_SCOPE.md`
17. `DECISION_DEPENDENCY_MAP.md`
18. `OWNER_REVIEW_SUMMARY.md`

Corrected Stage 3 integration addenda:

19. `CORRECTED_STAGE3_BASELINE_COMPARISON.md`
20. `CLAUDE_CORRECTIONS_INDEPENDENT_VERIFICATION.md`
21. `A1_VERSUS_A2_D1_ARCHITECTURE_COMPARISON.md`
22. `CORRECTED_STAGE3_TO_A2_MIGRATION_PLAN.md`
23. `UPDATED_OWNER_DECISION_GUIDE.md`
24. `IMPLEMENTATION_PRESERVATION_MATRIX.md`
25. `INTEGRATION_READINESS_REPORT.md`

Compatibility pointers retained for historical references:

- `UNRESOLVED_OWNER_DECISIONS.md`
- `06-unresolved-decisions-register.md`

`09-archive-inventory.tsv` and `MANIFEST-sha256.txt` remain provenance artifacts. The latter is regenerated after this audit.

## Precedence

1. Approved/frozen P0 Decision Record v0.2 and Blueprint v0.2, including PD-01–PD-12, D-01–D-09 and AC-01–AC-32.
2. Later owner-approved decision records, if separately evidenced.
3. Accepted Stage 2 contracts and their explicit limitations.
4. Current source/tests as evidence of behavior, never as contract approval.
5. Proposed Stage 3 records and A2 Rev2.
6. Teammate 1 and Teammate 2 reviews as independent evidence/recommendations.
7. Claude’s raw package and Astra’s proposal files.
8. Raw conversation, presentations and project context.

Where a lower-precedence source conflicts with P0, this package records the conflict and preserves P0. Where proposed documents conflict, no option is selected without an owner decision.

## Audit outcome at a glance

- **Contract completeness:** NO — the D1 core is specified, but participant discovery, affected-resource scope, authority-trigger coverage, approval lifecycle, direct-write enforcement, and schema lineage still contain owner-blocking decisions.
- **Security claim readiness:** NO — the proposal describes an enforceable conditional A2 protocol, but neither the current implementation nor the package’s unresolved assumptions support an A2 claim.
- **Implementation readiness:** NO — owner decisions, contract approval, component ownership, migration lineage and evidence gates must precede authorization.

## Frozen constraints preserved

The package preserves one-decision/one-attempt, fresh authorization, P0 pending-approval invalidation, human approval/self-approval rules, versioned CAS, mandatory evidence blocking, `OUTCOME_UNKNOWN`, internal-only SQLite tamper evidence, and no distributed-atomicity claim. No safe-retry, adapter, API, Control Center or research implementation is authorized by these documents.

## Evidence limits

The package audit did not execute archived code or tests. The current workspace source was inspected read-only. Historical test counts and reviewer claims remain historical evidence. No evidence establishes production adapter authentication, multiprocess ordering, process-kill recovery, OS/power-loss durability, or protection against privileged database modification.
