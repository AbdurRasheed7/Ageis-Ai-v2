# Proposed Traceability and Review Report

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Requirement traceability

| Requirement/invariant | Proposed clause | Enforcement mechanism | Evidence required | Current status |
|---|---|---|---|---|
| No post-commit covered mutation | A2 §4, Annex A | Resource barrier + generation + final validation | Sequence witness, forced pause race | Not implemented |
| No false committed/finalized status | A2 §4/§5/§13 | Durable T2/T3 acknowledgements | Fault injection/status matrix | Not implemented |
| No barrier expiry | A2 §6/§11/§12 | Participant state machine, no timers | Long-idle/restart test | Not implemented |
| Single-use decision/no blind retry | P0 PD-08/PD-09/PD-10 | Existing claim/recovery plus coordinator | Existing regressions + A2 crash tests | Partially current; A2 integration absent |
| CAS resource mutation | P0 D-07; A2 §6 | Existing resource transaction | CAS/concurrency tests | Existing mock behavior |
| Exact approval binding | Approval §2/§3 | Authenticated workflow + current Gateway predicate | Approval negative matrix | Workflow absent |
| Approval-time evidence | Approval §4 | Immutable evidence fields | Evidence persistence/migration tests | Missing current fields |
| Pending approval invalidation | P0 PD-05/D-05 | Coordinator-covered change triggers | Pending invalidation race | Current lifecycle needs contract integration |
| Participant scope completeness | A2 §16/02a | Frozen registry and readiness gate | Registry/multi-resource tests | Undefined/currently one mock |
| Direct write semantics | A2 §14 | ENFORCE/OBSERVE/OFF and capability boundary | Direct-write classification tests | Unimplemented |
| Stage 2 audit integrity | P0/Stage 2 | Existing complete-envelope hash chain | Existing audit suite | Retained; new events need approval |
| Honest durability claims | A2 §3 | Durability profile/claim level | Configuration and process-crash evidence | Current workspace not A2 |

## Reconciled findings

| Finding | Teammate 1 | Teammate 2 | Consolidated treatment |
|---|---|---|---|
| F1 revocation race | Resource barrier is required | Gateway-only checks insufficient | D1 barrier is load-bearing; no claim from current code |
| F2 lease/expiry | Separate defense | Revalidate freshness | Retain lease cap and resource clock; not a substitute for D1 |
| F3 recovery/live lease | Recovery must not revoke healthy work | Approval/A2 integration must preserve ownership | D1 barrier is distinct from worker recovery |
| F5 approver scope | Key/authority scope | Explicit tenant/environment | Approval contract requires exact match |
| F6 approval evidence | Independent of resource barrier | Credential/assurance/SoD missing | New authenticated workflow/evidence contract |
| F7 boundary/token | Mock is not production-authenticated; token binding required | Receipt and approval facts are distinct | Keep resource binding; add adapter authentication requirement |
| F9 epoch semantics | Must be aligned with authority generation | Proposed records conflict | OD-05; do not conflate resource epoch and authority generation |
| F10 SQLite | Single-process/thread evidence only | Shared transaction workflow needed | Multiprocess and crash evidence required |
| F11 legacy execution | Governed historical handling | Migration must preserve facts | Non-claimable, explicit migration classification |
| F12 delegation scope | Canonical IDs need encoding decision | Approval/A2 does not solve it | Separate owner decision; not A2 critical path |

## Current implementation impact

The current workspace contains `ExecutionGateway`, `MockDocumentStore`, SQLite repositories, identity/policy/registration models and approval validation, but no durable coordinator, barrier tables, participant registry, authority-key registry, authenticated approval decision use case or A2 migration. Current receipt/fence/CAS controls protect resource concurrency and invocation identity; they do not connect authority revocation to resource admission.

## Evidence classification

- **Verified/inferred current behavior:** source inspection of the current workspace and named tests from the prior implementation report.
- **Historical reviewer evidence:** Teammate reports and archived candidate test reports; not rerun in this drafting pass.
- **Proposed:** every A2/approval clause and test in this package.
- **Unverified:** process-kill durability, OS/power-loss durability, external adapters, multiprocess ordering, full authenticated approval endpoint, complete participant scope and privileged database attacks.

## Approval gates

Gate 0: package and unresolved decisions complete.  
Gate 1: independent contract/security review.  
Gate 2: owner decisions recorded.  
Gate 3: contract approval.  
Gate 4: implementation plan and ownership accepted.  
Gate 5: explicit implementation authorization.  
Gate 6: implementation verification.

No gate is implied by archive extraction, document completion, current tests, or this report.
