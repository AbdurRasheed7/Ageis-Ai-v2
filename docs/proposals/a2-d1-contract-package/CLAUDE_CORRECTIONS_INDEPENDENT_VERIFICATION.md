# Claude Corrections — Independent Verification

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Independent execution record

Working tree: extracted `omnirush_ai_corrected.zip`, with no archive code changes.

Commands:

```text
py -3.12 -m pytest -q -o addopts=   → 236 passed in 16.85s
py -3.12 -m ruff check src tests    → All checks passed
py -3.12 -m pip check                → No broken requirements found
```

The reported 236-test result is therefore independently reproduced. The archive does not include the mutation-check tool used to produce Claude’s mutation claims, so those mutation results were not independently rerun. No process-kill, multiprocess, power-loss or real-adapter test was run.

## F1–F12 disposition

| Finding | Claude change | Independent assessment | Tests/evidence | Status |
|---|---|---|---|---|
| F1 revocation after final Gateway check | Authority keys, atomic outbox recording, resource generation publication, snapshot-before-final-validation, generation check at mutation | Root cause is addressed only after publication completes. The commit-before-publication window remains and is explicitly tested/documented. This is not A2. | New revocation races, linearization, residual-window test; 236-suite reproduced | **FIXED AND VERIFIED for scoped A-1 behavior; NOT FIXED against A2** |
| F2 lease versus authorization expiry | Lease capped by earliest collected expiry; resource checks expiry | Code and named tests cover action/decision/credential/registration and other expiry sources. Clock skew remains untested. | F2 tests in correction suite | **FIXED AND VERIFIED within aligned-clock model** |
| F3 recovery of healthy execution | Resource `lease_view`, resource-clock gate, recovery refusal while live | Correctly prevents ordinary recovery from revoking an in-lease fence. This does not define an A2 authority-revocation operation. | Four recovery tests | **FIXED AND VERIFIED within declared model** |
| F4 replay after credential revocation | No source change; existing status replay pinned | Same-principal status replay remains allowed after revocation. No new side effect is created, but information-disclosure policy remains open. | Characterization test | **DEFERRED / UNRESOLVED owner policy** |
| F5 approver tenant/environment | Explicit approver context comparison | Root cause addressed in Gateway path; approval service is still absent. | Cross-tenant/environment tests | **FIXED AND VERIFIED for execution-time Gateway validation** |
| F6 approval-time assurance/SoD evidence | No source change | Correctly disclosed as deferred. Current execution-time eligibility is not approval-time evidence. | No test; source/report evidence | **NOT FIXED / DEFERRED** |
| F7-i mock boundary | Documentation/class docstring | Documents that the mock is unauthenticated and in-process. It does not add authentication. | Documentation only | **FIXED AS DOCUMENTATION; NOT VERIFIED AS PRODUCTION SECURITY** |
| F7-ii invocation-token/fence binding | Resource compares stored fence invocation token; mismatch writes no receipt | Root cause addressed in resource transaction. The unknown-fence caller-supplied receipt behavior remains a residual risk. | Three token-binding tests | **FIXED AND VERIFIED with residual limitation** |
| F8 dispatch claim-token/lease check | No source change | Still deferred because current Gateway path does not expose the historical multi-worker dispatch path. This is not resolved for future worker leasing. | No test | **NOT FIXED / DEFERRED** |
| F9 fencing epoch semantics | No source change | Epoch remains a resource-local label checked against its own fence, not a supersession mechanism. Proposed Stage 3 records remain inconsistent. | No test | **NOT FIXED / UNRESOLVED** |
| F10 SQLite transaction interference | Per-instance lock, owner tracking, nesting refusal, read locks | Addresses the declared single-process/thread-shared connection model. Cross-process behavior is not independently established. | Thread/concurrency/read tests | **FIXED AND VERIFIED for declared thread model; MP UNVERIFIED** |
| F11 historical in-flight rows | Existing historical-unverified handling retained | No new governed resolution path; live data is unknown. | Report/manual migration evidence only | **NOT FIXED / DEFERRED** |
| F12 delegation canonical-resource scope | No source change; delegation path not seeded in corrections | Remains unverified and potentially fails closed for real mock-document identities. | Report explicitly says delegation path untested | **NOT FIXED / UNVERIFIED** |

## New problems or residual risks introduced/retained

1. **A-1 residual race:** control-plane authority commits before asynchronous publication; a paused, prevalidated worker may mutate before publication. The candidate pins this window but does not remove it.
2. **No publication scheduler:** publication is invoked from the Gateway before execution, not from a durable independent scheduler.
3. **Outbox retry/operability:** no backoff, quarantine, last-error timestamp, retention or audit events for publication/fence revocation.
4. **Direct writes bypass outbox:** direct SQL/admin changes are not recorded or published.
5. **Clock skew:** Gateway-computed lease and resource-clock enforcement are not modeled under skew.
6. **Process scope:** thread tests use one process and one connection model; independent processes are not tested.
7. **Receipt read-lock mutation gap:** the report states the `receipt()` lock has no mutation check.
8. **Delegation gap:** authority-key collection and outbox hook are not exercised end-to-end for a delegated real mock-document operation.
9. **Schema v5 provisionality:** the corrected candidate’s schema is not approved for the current v4 workspace.

## Verification conclusion

Claude’s correction claims are substantially reproduced for the tests and code paths named. The candidate is suitable as a provisional source for preserving fixes during a future migration. It is not evidence that A-1 satisfies A2 and does not authorize merging or implementation.
