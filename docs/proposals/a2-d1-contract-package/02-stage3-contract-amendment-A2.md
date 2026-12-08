# Stage 3 Contract Amendment A2 — Revocation Coordination

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**  
**Relationship:** supplements the proposed Stage 3 records and completes the uploaded A2 Rev2 draft. It does not edit or replace frozen P0 documents. If approved, it supersedes conflicting proposed A-1 text only to the extent explicitly adopted.

## §1 Purpose and scope

This amendment specifies a D1 protocol under which a covered authority change cannot be reported `COMMITTED` until every registered participant in its frozen participant set has durably installed the required resource barrier.

Covered authority facts are principals, credentials, delegation grants, tasks, agent and tool registrations, approvals, policy activation, and approval-authority policy. The exact trigger-to-key mapping is normative only after OD-03 is approved.

The amendment does not cover uncoordinated changes, non-participant resources, incomplete-key attempts, single-use action/decision consumption, arbitrary clock inputs, or privileged direct database modification. Such cases cannot receive an A2 claim.

## §2 Definitions

- **Authority key:** a canonical key for a security-relevant fact read by execution authorization.
- **K(A):** complete authority-key set bound to attempt A’s resource fence.
- **Revocation R:** one durable request to apply a covered authority-reducing change; K(R) is its affected key set.
- **Covered attempt:** an attempt at a registered participant with a non-empty, validated K(A) produced by the trusted Gateway.
- **Barrier:** durable participant state `(authority_key, revocation_id)` that rejects covered mutations for affected keys.
- **Hard commit:** one control-plane transaction applying the authority change and changing the intent to `COMMITTED`.
- **Participant:** registered protected resource implementing §6.
- **In-doubt:** any non-terminal transition whose barrier may exist.
- **Claim level:** `A2_FULL`, `A2_PROCESS_CRASH_ONLY`, or `NOT_A2`.

## §3 Failure model and limits

The protocol is designed for coordinator/worker/participant crash-stop, arbitrary worker pauses, message loss/duplication/delay/reordering, participant/control-plane unavailability, and arbitrary clock behavior. Correctness of A2 MUST NOT depend on a clock; leases remain an independent defense.

The guarantee is conditional on: durable committed-store semantics, no stale-store restoration while claimed, a common participant serialization point for barrier and mutation, honest/authenticated coordinator and participant calls, complete key coverage, complete participant-set membership, and atomic mutation-plus-receipt and rejection-plus-receipt behavior.

The mock resource does not authenticate callers and its process-local lock does not establish multiprocess serialization. A real adapter must satisfy §6.4. WAL/NORMAL or other non-full durability is not evidence for power-loss A2; status must be limited to the approved claim level.

## §4 Guarantee and non-guarantees

### G-A2

For any covered R reported `COMMITTED`, and covered A relying on R at p ∈ P(R), if A’s mutation commits at p then it committed before R’s barrier was installed at p, and therefore before R’s hard commit. No covered relying attempt mutates p after R’s hard commit.

### G-STATUS and fail closed

`COMMITTED` requires durable T2. `FINALIZED` requires durable finish acknowledgements for every participant. No state may be called “published” or “complete”. A missing participant acknowledgement leaves the intent pending. A barrier never expires or disappears automatically.

### Non-guarantees

There is no distributed atomicity across the control plane and resource stores; no guarantee for non-participants, uncovered attempts, uncoordinated writes, stale snapshot restoration, malicious/unauthenticated mock callers, or arbitrary hardware failure. A mutation that commits before barrier installation is not undone. An unreachable resource leaves the request pending and may expose an already-running attempt until its independent lease expires.

## §5 Control-plane state machine

States: `INTENT`, `PREPARED`, `COMMITTED`, `FINALIZED`, `ABORTING`, `ABORTED`. Terminal states are `FINALIZED` and `ABORTED`.

| Transition | Guard and effect |
|---|---|
| T0 ∅→INTENT | ENFORCE mode, valid CO, valid keys, valid participant registry, unused or identical request key; persist intent, keys, participants and audit event. |
| T1 INTENT→PREPARED | Every participant has validated durable `begin`; persist barrier sequence witnesses and audit event. |
| T2 PREPARED→COMMITTED | Every participant is prepared and the authority CAS preconditions still hold; apply the authority change, intent state and audit event in one control-plane transaction. |
| T3 COMMITTED→FINALIZED | Every participant has validated durable `finish`; persist participant state and audit event. |
| T4 INTENT/PREPARED→ABORTING | Authorized cancellation or failed T2 precondition; persist reason/actor and audit event. |
| T5 ABORTING→ABORTED | Every participant acknowledges durable abort or tombstone; persist audit event. |

Forbidden: T2 and T4 both succeeding, skipping states, changing terminal states, committing without prepared evidence, aborting after T2, or deleting intents.

Every transition uses row-version CAS and commits its audit event atomically. Resolver bookkeeping is not a transition event.

## §6 Participant/resource contract

Required idempotent, durable operations:

- `begin_revocation(revocation_id, keys, intent_seq, registry_version)` installs one barrier per key and returns a validated durable `PREPARED` acknowledgement with `seq`.
- `finish_revocation(revocation_id)` increments affected authority generations and removes only this revocation’s barrier in one transaction.
- `abort_revocation(revocation_id)` writes an abort tombstone or removes this revocation’s barriers without a generation increment; a late begin is refused.
- `revocation_status`, `unresolved_revocations`, and participant sequence/status reads are read-only reconciliation operations.

Within the same authoritative transaction that decides a mutation, any barrier intersecting the fence’s K(A) rejects the mutation with `REJECTED_REVOCATION_IN_PROGRESS` and a definitive rejection receipt. The check occurs after receipt replay, fence/token/lease/key validation and before generation/CAS mutation. Mutation and receipt, and rejection and receipt, commit together.

Every barrier, decision and receipt carries a monotonic participant sequence witness. Fences bind resource, attempt, worker, invocation token, fencing epoch, lease, authority generation snapshot and K(A). A participant rejects missing, empty, malformed, unsupported or unrecognized key sets.

Production adapters MUST authenticate coordinator operations, durably acknowledge them, serialize them with mutations at the durable transaction level, expose reconciliation reads, attest receipt atomicity and document durability. The current mock cannot make those claims.

## §7 Ordering rules

`T0 durable → begin barrier durable → validated acknowledgement → T1 durable → T2 hard commit → finish barrier/generation durable → T3 durable`.

Abort is `T4 durable → abort/tombstone durable → T5 durable`. A barrier is removed only by finish after T2 or abort after T4. No timer, restart, timeout or resolver shortcut removes it. Gateway order remains fence registration, generation snapshot, final validation, mutation. No correctness argument relies on a clock.

## §8 Gateway behavior

The claim transaction and final validation transaction reject if any non-terminal intent covers a key in K(A), with `REVOCATION_IN_PROGRESS`. The lookup is inside the control-plane transaction. The Gateway never calls begin/finish/abort. A barrier rejection becomes a failed attempt with `operation_occurred=false`; the decision is consumed and retry requires fresh authorization.

The Gateway must verify participant registration and complete key coverage before fence registration. Empty or unknown keys fail closed. These checks do not replace the participant barrier.

## §9 Idempotency and concurrency

`(requested_by, request_key)` identifies one logical transition. Identical change specifications return the existing intent; different specifications conflict. Overlapping distinct transitions use per-revocation barrier rows and control-plane CAS. Concurrent resolvers may race safely because transitions and participant operations are idempotent/CAS-protected. Any no-op `ALREADY_APPLIED` semantics remain OD-08.

## §10 Resolver and crash recovery

The resolver is durable and acts forward only: INTENT retries missing begin and then T1; PREPARED attempts T2; COMMITTED retries finish and then T3; ABORTING retries abort and then T5. It never replays the protected mutation. Timeouts are ambiguous and never prove success/failure. Automatic abort is allowed only for a failed T2 precondition; no time-based abort is allowed.

## §11 In-doubt and governed resolution

Every non-terminal intent is visible with state, participant state, age as informational data, claim level, reconciliation classification and errors. Alarm thresholds never change state. `COMMITTED` cannot be aborted. Direct barrier release is prohibited unless the approved break-glass process applies; break-glass requires two authorized approvers, participant audit, and sets `A2_VOID` until reconciliation. Orphan barriers after restoration remain in-doubt and are never auto-released.

## §12 Outage semantics

- Resource unavailable before begin: remain `INTENT`; do not report committed.
- Partial participant preparation: remain `INTENT`; acknowledged barriers stay installed; abort reaches all participants, including tombstones for unknown participants.
- Resource unavailable after durable prepare: T2 may proceed; finish waits and the barrier remains.
- Resource unavailable after T2: remain `COMMITTED`; no abort; retry finish.
- Control plane unavailable: no transition; existing barriers remain; Gateway fails closed.
- Lost acknowledgements are reconciled by stable transition ID and status query, never assumed absent.
- Partial multi-resource completion never becomes global completion.

## §13 Audit and status evidence

Proposed audit events: `REVOCATION_INTENT_RECORDED`, `REVOCATION_PREPARED`, `REVOCATION_COMMITTED`, `REVOCATION_FINALIZED`, `REVOCATION_ABORT_DECIDED`, `REVOCATION_ABORTED`, `REVOCATION_RESOLUTION_ACTION`, `REVOCATION_BREAK_GLASS_RELEASE`, `REVOCATION_DIVERGENCE_DETECTED`, `REVOCATION_UNCOORDINATED_CHANGE_OBSERVED`, and `A2_CONFIG_CHANGED`.

Status returns state, protocol, claim level, durability profile, participant state/sequence, keys, change result, abort reason, `a2_void` and informational timestamps. Evidence is internally tamper-evident only and does not protect against a privileged database attacker.

## §14 Authority-change entry points and compatibility

The proposed `ENFORCE`, `OBSERVE`, `OFF` mode is stored in the control plane. In ENFORCE, covered authority-reducing writes must use the coordinator’s T2 capability; in OBSERVE they are labelled legacy/non-A2; OFF provides no A2 claim. A process configuration mismatch fails closed.

Direct SQL, restore tools and unsupported writes are outside the security boundary and never receive an A2 claim. Existing legacy outbox rows remain read-only compatibility evidence. Mixed-version deployments cannot claim A2. The direct-write policy is OD-04; the exact repository capability mechanism is OD-06.

## §15 Evidence and reconciliation protocol

Each acknowledgement is validated against transition ID, participant ID, operation, expected state, key set, registry version, sequence and durable status. An unparseable, stale, conflicting or regressing acknowledgement is uncertainty, not success. Reconciliation reads both stores without changing them, classifies:

- `CONSISTENT_INTENT`, `CONSISTENT_PREPARED`, `CONSISTENT_COMMITTED`, `CONSISTENT_FINALIZED`, or `CONSISTENT_ABORTED`;
- `DIVERGED_UNSAFE` when a barrier may have been released without an established hard commit;
- `ORPHAN_BARRIER` when the participant knows a transition absent from the control plane;
- `RESOURCE_UNAVAILABLE`, `CONTROL_PLANE_UNAVAILABLE`, or `EVIDENCE_INVALID`.

`DIVERGED_UNSAFE` sets `a2_void`, raises an alarm, and makes no automatic repair. Repeated reconciliation uses the same transition ID and creates no duplicate transition event.

## §16 Participant registry and scope

The participant registry is versioned, durable and immutable for every non-terminal transition. Each participant has an authenticated identity, adapter capability/version, resource scope, durability profile and current state (`ACTIVE`, `DRAINING`, `INACTIVE`). DRAINING accepts no new claims but must finish existing transitions. Registry changes cannot silently remove a participant from an active transition.

The coordinator freezes P(R) and K(R) at T0. The package does not resolve whether policy scope maps to an enumerable resource set, a tenant-wide participant set, or an explicit registered scope; OD-07 is mandatory. No multi-resource atomicity is implied.

## §17 Receipt and result semantics

Mutation receipts, definitive rejection evidence, barrier acknowledgements and finalization evidence are distinct records. A receipt is bound to transition/attempt where applicable, resource, operation, expected version, content hash, fence/token/epoch, authority key set, generation snapshot, sequence and resulting version. `APPLIED` proves resource mutation; definitive rejection proves non-execution; unavailable or mismatched evidence preserves uncertainty. No receipt authorizes an approval, and no approval proves mutation.

## §18 Authority-key registry and review gate

The closed registry and completeness gate are defined in `02a-annex-authority-key-registry-and-review-gate.md`. A2 cannot be enabled until every validation read is mapped, every write trigger is mapped, tenant/environment scope is defined, key normalization is validated, participant membership is frozen, migration readiness is verified and required tests pass. Unknown or unkeyed facts force `NOT_A2`.

## Annex A — Ordering argument

Let B be durable barrier installation, C hard commit, F finalization, s the generation snapshot, v final validation and m resource mutation. The protocol requires B → acknowledgement → C and F only after C. If B precedes m, the barrier rejects m before F; if m follows F, a pre-F snapshot fails generation comparison, while a post-F snapshot is followed by validation after C and fails current authorization. Therefore any successful m precedes B and hence precedes C. This is a contract proof conditional on participant durable serialization, complete keys, correct participant membership, authenticated operations and durable evidence; it is not an implementation result.

## Annex B — Required key coverage

Validation facts and proposed keys:

| Fact | Key |
|---|---|
| Acting/subject/approver principal | `principal:<id>` |
| Execution credential | `credential:<id>` |
| Approver credential set | `principal_credentials:<id>` |
| Task | `task:<id>` |
| Agent/tool registration | `agent_registration:<version>` / `tool_registration:<version>` |
| Delegation | `delegation:<id>` |
| Approval | `approval:<id>` |
| Active policy | `policy_scope:<tenant>/<environment>` |
| Approval authority | `authority_scope:<tenant>/<environment>` |

Action and decision rows remain single-use control-plane objects and are not authority keys only if the owner confirms that interpretation. Any newly read security fact requires a registry revision and review gate rerun.
