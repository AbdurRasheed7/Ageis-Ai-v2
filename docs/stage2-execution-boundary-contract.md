# Stage 2 Execution-Boundary Contract

**Status:** Stage 2 contract; the first Stage 3 document-store execution increment is implemented.

Before a future Action Gateway commits an execution attempt, it must perform a
fresh authoritative transaction check. A persisted approval state by itself is
not authorization.

## Required checks

The gateway must re-read and bind:

- action ID, decision ID, approval ID, and global action fingerprint;
- `decision.action_id == action.action_id` and matching fingerprints;
- action, decision, and approval lifecycle states;
- action/decision/approval UTC expiry and exact timestamp consistency;
- action and decision authorization-binding hashes;
- approval policy snapshot and approval-authority policy version;
- acting principal and subject principal, including tenant and environment;
- current credential status, expiry, revocation, scopes, and assurance;
- current delegation scope, validity, and row version where delegation applies;
- current agent/tool registration versions, status, hashes, and capability version;
- active policy version and policy snapshot hash;
- resource preconditions and the adapter/resource compare-and-set contract;
- execution idempotency key and single-use decision state;
- mandatory audit durability before protected invocation.

Expiry must be checked using the trusted UTC clock and the applicable same-process
monotonic deadline immediately before the execution-attempt transaction commits.
The transaction must roll back on any failed check. The external resource
compare-and-set and invocation remain future Action Gateway responsibilities.

Stage 2's `persist_execution_attempt()` performs only persistence-bound checks:
state, action/decision/approval relationships, UTC expiry, binding consistency,
and the single-use CAS transitions. The Stage 3 `ExecutionGateway` performs
the current principal, credential, delegation, registration, policy, authority,
and document-resource checks before calling the registered mock document store.
SQLite and the resource store remain separate transactional systems; distributed
atomicity is not claimed. File, email, API, SDK, and general safe-retry paths
remain outside this increment.
