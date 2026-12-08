# Proposed A2/D1 Acceptance Criteria and Test Matrix — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

No tests were added or executed for this audit. The matrix specifies future evidence and must not be read as current verification.

## Evidence classes

- **U:** unit/domain/repository evidence.
- **I:** same-process integration evidence across control plane and mock participant.
- **MP:** independent-process/multiprocess evidence.
- **CR:** crash/termination/restart evidence.
- **RA:** real-adapter conformance evidence.
- **PF:** power-loss/OS durability evidence; software tests cannot establish it universally.

## Acceptance matrix

| Requirement ID | Test ID | Preconditions and steps | Expected state/effect/evidence | Failure behavior | Evidence class |
|---|---|---|---|---|---|
| A2-01 barrier ordering | T-A2-01 | Prepare covered attempt; pause after final validation; install barrier, T1, T2; resume mutation | mutation rejected; document unchanged; rejection receipt sequence after barrier; attempt FAILED/false; audit links all IDs | any applied receipt after T2 blocks claim | I/MP |
| A2-02 before-barrier ordering | T-A2-02 | Force mutation to serialize before begin barrier | mutation may apply once; receipt sequence < barrier sequence; revocation can still complete | mutation after barrier is not accepted as before-barrier | I |
| A2-03 partial barrier | T-A2-03 | Two participants; first begin commits, second unavailable | intent remains INTENT; first barrier remains; no T2; status lists partial preparation | no global COMMITTED/FINALIZED report | I/CR |
| A2-04 lost begin ack | T-A2-04 | Commit begin then drop response | stable-ID status/retry returns same PREPARED evidence; no duplicate barrier | silence never advances state | I/CR |
| A2-05 lost hard-commit response | T-A2-05 | Inject ambiguity around T2; restart coordinator | fresh control-plane read determines PREPARED or COMMITTED; resolver acts accordingly | no finish/abort before read | CR |
| A2-06 post-T2 outage | T-A2-06 | Commit T2; make participant unavailable before finish | COMMITTED persists; barrier remains; no abort; finish retries | no stale mutation or false FINALIZED | I/CR |
| A2-07 abort safety | T-A2-07 | INTENT/PREPARED abort path; delay/reorder begin | T4 durable before abort/tombstone; late begin refused; ABORTED only after acknowledgements | abort after T2 rejected | I/CR |
| A2-08 no expiry | T-A2-08 | Hold PREPARED, advance clocks, restart and resolve repeatedly | barrier remains until finish/abort; age never changes state | timeout cannot release barrier | I/CR |
| A2-09 conflicting transitions | T-A2-09 | Submit overlapping change specs concurrently | deterministic CAS winner; loser conflict/abort; independent barrier rows preserved | no transition removes another’s barrier | I/MP |
| A2-10 participant discovery | T-A2-10 | Register/remove/drain participant during active transition; policy change with incomplete scope | P(R) frozen; new participant not silently omitted; incomplete scope cannot COMMIT | A2 claim forced NOT_A2/pending | I |
| A2-11 key completeness | T-A2-11 | Instrument all validation reads and mutate each authority fact | every fact maps to K(A)/K(R); missing/unknown key rejects before fence | no empty-key A2 fence | U/I |
| A2-12 tenant isolation | T-A2-12 | Two tenants; revoke A and execute B | B remains valid; A barriers/generations do not affect B | cross-tenant approver/resource rejected | I |
| A2-13 direct write | T-A2-13 | Perform supported repository write outside coordinator in each mode | ENFORCE rejects; OBSERVE labels legacy non-A2; OFF makes no claim | never report A2 for direct write | U/I |
| A2-14 stale worker | T-A2-14 | Worker pauses with old token; barrier/finalization completes; worker resumes | old token/generation rejected; no mutation; bound receipt or definitive rejection | ambiguity remains unknown | I |
| A2-15 control-plane outage | T-A2-15 | Make control plane unavailable at claim/final validation | no new protected invocation; existing resource barriers persist | no fallback authorization | I/CR |
| A2-16 resource outage | T-A2-16 | Resource unavailable before begin and after prepare | before begin INTENT; after prepare T2 may proceed; finish pending | no false COMMITTED before barrier ack | I/CR |
| A2-17 repeated recovery | T-A2-17 | Run resolver concurrently and repeatedly at every state | one transition event per state; same terminal result; no redispatch | CAS loser rereads | U/I/MP |
| A2-18 unknown result | T-A2-18 | Lose mutation response and receipt access; retry recovery | OUTCOME_UNKNOWN preserved; apply invoked once | no blind redispatch or false failure | I/CR |
| A2-19 receipt binding | T-A2-19 | Reuse token with changed resource/operation/version/content/fence | mismatch rejected; no mutation; original receipt preserved | never treat mismatched receipt as evidence | U/I |
| A2-20 approval authentication | T-APR-01 | Submit approve/deny with absent or substituted identity | reject; no approval/action/audit change | no client-nominated approver | I |
| A2-21 approval eligibility | T-APR-02 | Try agent/service, cross-tenant, expired/revoked/insufficient assurance/role/scope and self-approval | reject; no executable approval | stable reason and audit failure evidence | U/I |
| A2-22 approval evidence | T-APR-03 | Approve exact action using credential version and assurance | immutable evidence records all required fields without secrets | missing evidence blocks execution | U/I |
| A2-23 approval transaction | T-APR-04 | Fail approval CAS, action CAS and audit append independently | entire control-plane transaction rolls back | no partial executable approval | I |
| A2-24 approval revocation | T-APR-05 | Revoke approval credential/policy after approval before execution | result follows owner-approved lifecycle; current execution fails if ineligible | unresolved semantics block acceptance | I |
| A2-25 migration lineage | T-MIG-01 | Migrate populated current v4 and archived candidate v5 fixtures | explicit labels, preserved history, valid audit chain, no invented fields | rollback on malformed/duplicate data | U/I |
| A2-26 newer code guard | T-MIG-02 | Open newer A2 database with old code | startup refuses before claim/write | no mixed-version A2 claim | I |
| A2-27 multiprocess | T-MP-01 | Coordinator/Gateway/participant in separate processes sharing stores | T-A2-01, T-A2-05, T-A2-09 hold | failure limits claim level | MP |
| A2-28 process termination | T-CR-01 | Kill process after T0, begin, T1, T2, finish and before outcome | resolver recovers same transition/attempt; no duplicate mutation | unknown preserved where evidence unavailable | CR |
| A2-29 durability | T-DUR-01 | Assert configured journal/synchronous/flush profile | claim level matches configuration; no power-loss claim from normal tests | A2_FULL unavailable without attestation | U/CR/PF |
| A2-30 real adapter | T-RA-01 | Run barrier, auth, receipt and crash suite against each production adapter | adapter conformance independently established | mock results cannot substitute | RA |

## Test reporting rules

Every executed test must state whether it was unit, integration, multiprocess, crash/restart, real-adapter or durability evidence; exact command; pass/fail; whether it reproduced an unsafe behavior; and limitations. A close/reopen test is not a process-crash test. An in-process lock is not multiprocess proof. A passing test cannot upgrade a finding without the required owner approval and reverted-edit/mutation evidence where specified.
