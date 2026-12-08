# Canonical Owner Decision Register

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

This is the single canonical register for owner decisions in this package. It contains **27 unresolved decisions**. Every proposal reference to `OD-nn` uses the identifiers below. The register records questions only; it does not select an option for the owner.

| ID | Owner decision question | Why it matters | Initial A2 consequence if unresolved |
|---|---|---|---|
| OD-01 | When is a covered authority change reported `COMMITTED`? | Defines the hard linearization point relative to resource barriers. | No A2 commit claim. |
| OD-02 | What happens when a required participant is unavailable? | Determines whether safety blocks, fails, or falls back to a weaker clock-based mode. | No commit for the affected transition. |
| OD-03 | Which authority-change classes and trigger-to-key mappings are covered? | A class without complete key and participant mapping can bypass the claim. | Exclude the class. |
| OD-04 | Which direct or administrative writes are permitted, and how are unsupported writes labelled? | Writes outside the coordinator can bypass barrier ordering. | No A2 claim for those writes. |
| OD-05 | How do execution fencing epochs, authority generations and barrier sequences relate? | They are separate ordering domains and must not be conflated. | No resource contract claim. |
| OD-06 | What repository, facade, capability or database enforcement mechanism controls covered writes? | Determines resistance to supported-path direct-write bypass. | `ENFORCE` cannot be claimed. |
| OD-07 | How is the finite participant registry complete, versioned, and changed? | Every covered execution must be represented in the frozen participant set. | No claim outside provably complete membership. |
| OD-08 | What does an idempotent `ALREADY_APPLIED` result mean at T2? | Controls retry, status and audit semantics for already-satisfied changes. | Transition semantics remain open. |
| OD-09 | What are the authority-key encoding, normalization and length rules? | Exact K(A)/K(R) equality is required for coverage proof. | Incomplete-key attempts are `NOT_A2`. |
| OD-10 | What happens to an approval after approver authority or credential revocation? | Separates historical approval evidence from current execution eligibility. | Approval-required operations excluded. |
| OD-11 | How are assurance levels ordered and compared? | “Minimum assurance” needs a versioned, testable predicate. | Approval claim excluded. |
| OD-12 | What authenticated approval endpoint/use case and principal resolver are authoritative? | Fixture or raw repository approval is not authenticated approval evidence. | Approval-required operations excluded. |
| OD-13 | Which transaction boundary owns approval, action and audit state? | Prevents partial approval/security evidence transitions. | Approval claim excluded. |
| OD-14 | Which approval-time credential, authority, policy, tenant, environment and SoD evidence is required? | Current eligibility cannot reconstruct approval-time facts. | Approval claim excluded. |
| OD-15 | What physical schema version numbering is authoritative? | Current workspace is v4; candidate evidence reports v5. | No migration authorization. |
| OD-16 | What durability profile may be claimed? | Process-crash, power-loss and restore claims require different evidence. | Use only an explicitly labelled weaker claim. |
| OD-17 | Is break-glass permitted, by whom, and with what two-person/audit rules? | Unsafe release can reopen a revocation race. | No automatic barrier release. |
| OD-18 | Who owns resolver execution, alerts, retries and retention? | In-doubt barriers require durable operational ownership without expiry. | Readiness remains open. |
| OD-19 | May a revoked credential read prior execution status, and under what policy? | Status replay can disclose information even without a new mutation. | Status behavior is outside the claim. |
| OD-20 | How are delegated resource scopes encoded and validated? | Delimiter-sensitive identifiers can break delegated scope matching. | Delegated real-resource flows excluded. |
| OD-21 | How are legacy in-flight `EXECUTING` rows classified and handled? | Historical rows may not have the evidence required for A2. | Such rows remain non-claimable. |
| OD-22 | Which transition, divergence and A2-void events may be added to the audit catalog? | P0 audit behavior is frozen and new evidence needs explicit approval. | No stronger audit claim. |
| OD-23 | Must authority, approver, action, resource, tenant and environment match exactly? | Prevents cross-scope confused-deputy behavior. | Approval/cross-scope operations excluded. |
| OD-24 | Are multi-resource transitions included, and what participant semantics apply? | Separate stores do not provide distributed atomicity. | Multi-resource operations excluded. |
| OD-25 | What happens after stale snapshot restore or rollback? | Restore can silently remove barriers or resurrect authority. | Reconcile and mark `NOT_A2` before resuming. |
| OD-26 | What logical schema additions, backfills and migration lineage map to the approved physical versions? | Logical A2 entities must not be confused with a physical version number. | No schema implementation or claim. |
| OD-27 | What is the disposition of Claude’s A-1 authority-generation/outbox design? | A-1 is useful candidate evidence but does not satisfy the selected D1 barrier-before-hard-commit ordering. | Retain only as provisional/legacy compatibility or separately approve a distinct weaker capability; do not call it A2 without a new claim. |

## Register rules

1. An owner decision may resolve one or more clauses, but the identifier remains stable.
2. A recommendation elsewhere in the package is not an owner decision.
3. The initial scope may exclude a decision’s subject, but the exclusion must be explicit and must not weaken frozen P0 requirements.
4. No `OD-nn` reference may be assigned a different meaning in another package document.
