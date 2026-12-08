# Proposed Traceability and Finding Disposition — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## F1–F12 disposition

| ID | Original finding and evidence | Proposed resolution/section | Test/evidence | Status | Owner approval | Blocks |
|---|---|---|---|---|---|---|
| F1 | Revocation after final Gateway check can mutate before publication; source-confirmed and historical PoC | D1 barrier ordering; `STAGE3...` §§1–5 | T-A2-01, T-A2-02; not executed | Resolved by proposed contract; not implemented | Yes | A2 claim |
| F2 | Lease can outlive authorization expiry; historical source/test evidence | Retain lease as independent defense; resource clock remains authoritative | Existing historical tests; no rerun | Deferred carry-over | No for D1, yes for clock-bound fallback | A2_FULL only if profile requires |
| F3 | Recovery can interfere with healthy in-lease execution | Separate worker recovery from authority barrier; live lease must not be reclaimed by ordinary recovery | Historical tests; T-A2-14 | Resolved by proposed distinction; implementation absent | No for core, yes for authority-revoke path | D2/approval integration |
| F4 | Revoked credential may replay existing attempt status | Explicit status-read authorization decision | Historical review; no current resolution | Unresolved | Yes | Approval/status claim |
| F5 | Approver tenant/environment check missing in earlier candidate review | Approval contract §3 exact T/E match | Historical F5 test; current workspace review needed | Resolved by proposed contract; endpoint absent | No if independently verified | Approval claim |
| F6 | Approval-time credential/assurance/SoD evidence absent | Approval contract §4 and authenticated workflow | No current implementation evidence | Unresolved/deferred | Yes | Complete approval claim |
| F7-i | Mock resource boundary unauthenticated/self-callable | Adapter conformance and explicit mock limitation | Boundary statement/review evidence | Resolved as limitation, not production fix | Yes for adapter scope | Real-adapter claim |
| F7-ii | Invocation token/fence binding defect in historical candidate | Participant §6 exact binding and T-A2-19 | Historical candidate tests; current source differs | Proposed resolution; current A2 unimplemented | Yes for contract | Resource claim |
| F8 | Dispatch does not verify claim ownership/lease in historical proposal | Contract requires dispatch ownership checks | Historical source/review | Deferred carry-over; must reconcile with current Gateway contract | Yes if retained | Implementation readiness |
| F9 | Epoch not advanced/compared consistently; R2 conflicts with clarification | Distinguish epoch/generation/barrier; OD-05 and participant membership OD-07 | No accepted resolution | Unresolved | Yes | A2 claim |
| F10 | Shared SQLite transaction/concurrency concerns | Explicit process model plus MP tests and startup/durability gates | Historical single-process evidence only | Partially resolved by contract; MP unverified | Yes for deployment claim | MP claim |
| F11 | Legacy in-flight records lack governed resolution | Migration preserves and marks non-claimable; reconciliation | Historical migration evidence; T-MIG-01 proposed | Deferred/unresolved live-data question | Yes | Migration readiness |
| F12 | Delegation scope cannot represent canonical mock resource IDs | Separate encoding/fingerprint decision | Historical F12 tests | Unresolved, outside immediate D1 | Yes for delegated claim | Delegated A2 claim |

## Outbox proposals P-1–P-10

| Proposal | Disposition | Reason and contract impact |
|---|---|---|
| P-1 circuit breaker/cap/isolation | Operationally recommended | Supports resolver availability; cannot establish A2; owner/deployment decision |
| P-2 backoff | Operationally recommended | Reduces outage amplification; must never expire a barrier or drop a transition |
| P-3 quarantine deterministic failure | Needs redesign | A2 must escalate stuck barriers/in-doubt states; never silently skip/delete |
| P-4 last error/time/status summary | Required minimum | Needed for in-doubt governance and truthful operator status |
| P-5 publisher/resolver ownership/alerts | Required owner decision | A durable coordinator needs an accountable resolver |
| P-6 audit events | Required if event catalog extended | P0 mandatory audit behavior is frozen; explicit approval required |
| P-7 retention | Later governance | Cannot delete unresolved evidence; retention must preserve exported proof |
| P-8 key validation | Required security prerequisite | Invalid key cannot enter a transition that claims A2 |
| P-9 replace `complete` report | Superseded by intent status | Per-transition state/claim level is required |
| P-10 return revocation ID | Required API behavior | Stable transition identity is needed for idempotent recovery |

## Global disposition rules

“Resolved by contract” means the proposed package states a target behavior; it does not mean implemented, tested or owner-approved. Any item marked unresolved or partially resolved blocks the corresponding security claim. Historical findings remain preserved even where a new proposal supplies a mitigation.
