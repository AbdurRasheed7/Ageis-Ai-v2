# Initial A2 Scope and Security Claim

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

This document separates the recommended narrow first claim from the broader future A2/D1 architecture. It is a scope proposal, not an owner decision.

## Included in the initial claim

The proposed first claim covers exactly:

1. One explicitly registered, versioned `MockDocumentStore` participant instance.
2. One fixed tenant/environment scope.
3. One authority-change class: revocation of an execution credential identified by a canonical `credential:<id>` key.
4. One protected operation: the existing versioned mock-document update.
5. One trusted Gateway-generated execution context with complete K(A), including the credential key and every other key required by the owner-approved initial registry.
6. One D1 coordinator using durable `INTENT → PREPARED → COMMITTED → FINALIZED` and governed pre-commit abort states.
7. Authenticated coordinator-to-participant calls and resource-side barrier/mutation serialization in the participant’s authoritative transaction domain.
8. A process-crash-only durability claim unless a stronger owner-approved and attested profile exists.

## Exact security claim

For the registered participant, fixed scope, covered credential-revocation class and complete execution contexts:

> After the coordinator durably reports the credential revocation `COMMITTED`, no covered mock-document update relying on that credential may subsequently commit at that participant.

An update that committed before barrier installation may stand. No rollback or distributed atomicity is implied. The claim is unavailable whenever any required premise is false.

## Completeness proof for the finite participant registry

The initial claim is valid only if all of the following are true and evidenced:

- the participant registry is versioned, durably stored and authoritative for the fixed tenant/environment;
- every eligible mock-document execution must resolve its resource identity through the trusted Gateway;
- Gateway admission rejects an unregistered, draining, disabled or version-mismatched participant;
- T0 stores the registry version and the complete frozen participant set;
- participant registration, removal and drain operations are coordinated and cannot silently change an in-flight set;
- the participant exposes authenticated identity, scope, lifecycle and readiness evidence;
- caller-supplied participant lists cannot add or omit members from the authoritative set;
- any resource or execution not provably covered is labelled `NOT_A2` and is excluded from the claim.

For the one-participant MVP, the proof is an exact registry lookup and scope equality, not a claim that an arbitrary tenant-wide resource universe has been enumerated.

## Relationship of ordering values

- **Execution fencing epoch:** resource-local ordering/supersession value for a fence and worker. It protects execution-fence reuse and is not an authority revocation counter.
- **Authority generation:** per-authority-key value representing the resource’s finalized view of an authority fact. It changes only under the approved barrier finalization semantics.
- **Barrier sequence:** participant-local ordering witness for one transition’s begin/finish/abort operations. It proves participant operation order and is not a lease or authority generation.

The initial claim must bind the execution’s K(A), fence evidence, authority-generation snapshot and transition/barrier evidence explicitly. The values must not be substituted for one another. Exact recovery and supersession semantics remain subject to OD-05.

## Direct-write enforcement and limits

In proposed `ENFORCE` mode, covered credential revocations must enter through the coordinator capability. The implementation must classify raw SQL, restore tools, unsupported repository methods and administrative edits as outside the A2 boundary and report affected operations `NOT_A2`.

Capability/facade enforcement, transaction-scoped authorization and/or database triggers remain owner decisions under OD-04 and OD-06. File permissions and repository conventions do not protect against a privileged database editor. Therefore the initial claim does not cover privileged direct database modification unless a separately approved enforcement mechanism proves it.

## Explicit exclusions

The initial claim excludes:

- approval-required operations, while preserving all P0 approval requirements;
- principal, delegation, task, registration, policy, approval and authority-policy changes;
- resources outside the one registered participant and fixed scope;
- incomplete or caller-supplied-only key sets;
- multi-resource transitions;
- delegated real-resource flows;
- raw SQL, restore tools and unsupported writes;
- stale/restored stores until reconciliation;
- production/external adapters;
- power-loss durability claims;
- status-read authorization after credential revocation;
- historical in-flight rows lacking required evidence.

Each exclusion narrows the claim; it does not approve a bypass of P0 or any frozen contract.
