# Independent A2/D1 Contract Audit — Pre-Approval Gate

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**  
**Review type:** independent read-only security, architecture and contract-consistency audit  
**Date:** 2026-11-03

## Scope and evidence

This audit inspected the current workspace P0 baseline, current source/schema, the proposal directory, Stage 3 R1/R2/clarification, the incomplete A2 Rev2 upload, Claude’s raw A2 package, Teammate 1’s resource review, Teammate 2’s approval review, nested source snapshots and historical evidence manifests. No archived code was executed. No source, tests, schemas, migrations or frozen documents were modified.

## Critical findings

### C-01 — Participant discovery is not contract-complete

The package freezes P(R) at T0 but does not define how a tenant-wide policy, credential, registration or permission change discovers every affected protected resource and active fence. A caller-supplied participant list is unsafe; an adapter registry without scope completeness is insufficient. An unregistered resource can bypass the A2 guarantee. This blocks broad authority classes and the A2 claim until a finite participant model or narrower scope is approved.

### C-02 — Authority trigger coverage is asserted but not mechanically closed

The key registry lists principal, credential, delegation, task, registrations, approvals and policy scopes, but the package does not define a complete operation-by-operation K(R) derivation for every repository/admin path, including permission/profile changes and dynamic policy selection. “Every write maps to a key” is a gate requirement, not evidence that the mapping exists. This blocks implementation and A2 claim readiness.

### C-03 — Epoch semantics remain contradictory

Stage 3 R2 describes recovery advancing a resource epoch and invalidating previous tokens. The final clarification and A-1 material preserve independent active tokens and token-specific revocation. The proposal says these are unresolved but does not choose the exact receipt/fence behavior needed by the ordering proof. This blocks resource-contract approval.

### C-04 — Approval security is not complete

Teammate 2’s review identifies absent authenticated approval submission, missing approval-time credential/assurance/SoD evidence and incomplete approval lifecycle semantics. The proposal correctly records these gaps, but they remain owner-blocking. A2 can be scoped to execution barriers without claiming approval completeness; the package must not present approval security as resolved.

### C-05 — Schema lineage is not established

Current workspace evidence is physical schema v4. Archived candidate evidence is physical schema v5. Proposed A2 material discusses logical additions sometimes labelled v6. No approved record establishes v5 as a supported current migration step. The package must retain the v4/v5 distinction and obtain an owner-approved physical migration path for the logical A2 additions before implementation.

### C-06 — Direct-write and admin control is an assumption

The proposed ENFORCE mode routes covered writes through a coordinator capability, but the mechanism is unspecified and the P0 threat model excludes a privileged database attacker. The package cannot claim that repository routing prevents raw SQL or restore-tool changes. Such writes must be non-A2 or cause fail-closed/readiness failure; exact behavior needs approval.

### C-07 — Acceptance criteria are specifications, not evidence

The package has no executed A2 tests. Multiprocess ordering, process termination, crash durability, ambiguous acknowledgements, real adapter authentication and power-loss behavior remain unverified. Historical test reports are not current independent verification.

## Protocol challenge

The D1 proof is coherent only under these premises: B is a durable resource-side barrier; every covered attempt carries every relevant key; P(R) is complete and immutable; barrier/mutation transactions share one total order; T2 occurs only after validated barrier acknowledgements; finish occurs only after T2; and coordinator/participant operations are authenticated and idempotent. If any premise fails, the result is `NOT_A2` or a narrower claim, not an implicit guarantee.

Partial installation is correctly fail-closed: acknowledged barriers remain and T2 does not occur. Lost acknowledgements are ambiguous and require stable-ID status queries. Resource outage before begin leaves INTENT; outage after prepare may permit T2 but blocks finalization. A coordinator crash must replay from durable intent. Abort is safe only after a durable T4 decision and proof that T2 did not commit. These points are sufficiently specified at the protocol level, but participant discovery and scope completeness remain the decisive gap.

## Approval integration audit

The package retains Teammate 2’s requirements: authenticated human identity, exact tenant/environment, human-interactive current credential, assurance/role/scope, exact action binding, self-approval prevention, approval-time evidence, atomic approval/action/audit transition, current Gateway revalidation, and distinction between approval and resource receipt. It explicitly records that the current implementation lacks the workflow/evidence. This is honest but not complete; approval security must not be marked resolved until the owner decides lifecycle and assurance semantics and the required workflow is specified/implemented/tested.

## Verdicts

### A. Contract completeness: **NO**

The D1 ordering and failure model are substantially specified, but the package is not internally closed enough for approval because participant discovery, scope completeness, authority-trigger mapping, epoch semantics, approval lifecycle/evidence, direct-write control and physical schema lineage remain unresolved.

### B. Security claim readiness: **NO**

The proposed contract defines a conditional enforceable A2 guarantee, but the current system has no coordinator/barrier implementation and the proposal’s conditions are not evidenced. The package may support a future A2 claim only after the gates, participant registry, key coverage review, approval decisions, and required evidence pass.

### C. Implementation readiness: **NO**

Implementation authorization must wait for owner decisions, contract approval, schema-lineage selection, shared-file ownership, adapter/participant scope approval and the Gate 0–5 sequence. This audit does not authorize implementation.

## Exact blockers

1. Participant discovery and finite scope model.
2. Complete authority-change/K(R) mapping.
3. Epoch versus generation semantics.
4. Approval workflow, evidence and approved-record invalidation semantics.
5. v4/v5/A2 migration lineage and newer-schema startup behavior.
6. Direct-write/admin semantics and claim-level policy.
7. Durability/claim-level policy and resolver ownership.
8. Acceptance evidence plan for MP/CR/RA/PF classes.

## Final owner-action statement

The package is suitable for owner review as a risk-exposing proposal. It is not suitable for implementation approval until the numbered owner decisions and blockers are resolved in writing.
