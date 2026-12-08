# Proposed A2/D1 Acceptance Criteria and Test Matrix

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

No tests were added or run for this package. Existing passing tests are evidence of the current increment only and do not establish A2.

## Acceptance criteria

| ID | Criterion | Evidence required |
|---|---|---|
| A2-AC-01 | No covered relying applied receipt is ordered after a committed barrier | Resource sequence witness plus exhaustive modeled interleavings |
| A2-AC-02 | Status never reports COMMITTED/FINALIZED before durable evidence | State-machine and fault-injection tests |
| A2-AC-03 | T2 cannot start before every validated participant barrier acknowledgement | Causal trace and held-ack test |
| A2-AC-04 | Barriers are removed only by finish after T2 or abort after T4 | Idle, clock, restart and direct-call negatives |
| A2-AC-05 | Unresolved barriers block affected keys but not unrelated keys | Resource mutation matrix |
| A2-AC-06 | T2 and T4 are mutually exclusive | Concurrent CAS stress |
| A2-AC-07 | Every crash point resumes without violating A2 | Process-kill/restart tests |
| A2-AC-08 | Duplicate intents/resolvers/participant calls are idempotent | Repeated and concurrent request tests |
| A2-AC-09 | Participant outage remains pending and never falsely committed | Fault-injection and recovery |
| A2-AC-10 | Soft block works at claim and final validation; barrier alone is sufficient | Barrier-disabled/soft-block-disabled negative controls |
| A2-AC-11 | Transition audit events are atomic and chain-verifiable | Audit failure and chain checks |
| A2-AC-12 | Legacy/migrated records are non-A2 and preserved | Populated migration fixtures |
| A2-AC-13 | Key completeness and tenant isolation hold | Instrumented validation-read test and two-tenant tests |
| A2-AC-14 | Every load-bearing guard has a reverted-edit check | Mutation suite |
| A2-AC-15 | Reports state all model/evidence limits | Review report inspection |
| APR-01 | Approval decisions derive authenticated identity | Auth/authentication negative tests |
| APR-02 | Approval/action/audit transitions are one transaction | Injected CAS/audit failures |
| APR-03 | Approval evidence records credential/version/assurance/SoD | Evidence schema tests |
| APR-04 | Cross-tenant, stale, expired and self-approval are rejected | Approval matrix |
| APR-05 | Approval and A2 boundary races follow owner-approved semantics | Forced interleavings |

## Required scenarios

1. Worker pauses after final validation; barrier installs and transition commits; worker resumes: resource rejects, no mutation.
2. Worker mutates before barrier: mutation may stand and has a sequence lower than barrier.
3. Worker resumes after barrier before T2: reject and retain evidence even if transition later aborts.
4. Lost begin/finish/abort acknowledgement: query stable transition ID; do not infer outcome.
5. Coordinator crash after T0, begin, T1, T2, finish and T3; fresh resolver completes safely.
6. Resource outage, control-plane outage, partial participant set, orphan barrier and stale restore.
7. Same request key/different specification conflict; concurrent overlapping transitions; T2/T4 race.
8. Old invocation token, foreign token, old generation, unrelated key and malformed key.
9. Authenticated approval decision, credential revocation after approval, policy/registration/delegation invalidation, cross-tenant approver, SoD and assurance ordering.
10. v4 current-workspace database and archived v5 candidate fixtures migrate without loss; older code refuses a newer A2 database.

## Evidence limits

In-process SQLite tests cannot establish external adapter authentication, network partitions, multiprocess ordering, power-loss durability, real filesystem flush behavior, arbitrary machine failure, or privileged database-attacker resistance. A close/reopen test is not a process-crash test. A passing test that reproduces unsafe behavior is a defect reproduction, not a security pass.
