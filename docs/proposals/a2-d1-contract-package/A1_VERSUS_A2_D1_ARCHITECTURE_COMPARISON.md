# A-1 Versus A2/D1 Architecture Comparison

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Core sequence

| Concern | Claude A-1 | Selected A2/D1 |
|---|---|---|
| Authority change | Control-plane row commits first | Durable transition intent precedes barrier |
| Resource enforcement | Asynchronous outbox publication bumps per-key generation | Resource barrier is durably installed before hard authority commit |
| Hard commit point | Existing authority row commit | T2 authority change plus intent `COMMITTED` |
| Resource finalization | Generation publication is later and independent | Finish removes barrier and advances generation after T2 |
| Unpublished window | Exists; bounded by lease/freshness checks | Required barrier-before-commit ordering removes the post-hard-commit window for covered participants |
| Outage semantics | Pending outbox; final Gateway check still applies | Intent remains pending; no hard commit before required barrier acknowledgements |
| Atomicity | No cross-store atomicity | No cross-store atomicity; ordered, recoverable protocol |
| Recovery | Retry publication by revocation ID | Durable coordinator/resolver advances or aborts transition; no barrier expiry |

## Reusable without architectural change

- Authority-key naming concept and validation direction, after completion of the approved key registry.
- Resource-side CAS and mutation-plus-receipt atomicity.
- Invocation-token binding and receipt binding.
- Resource trusted-clock and lease-view concepts.
- SQLite per-instance transaction serialization for the declared thread-sharing model.
- Audit complete-envelope hashing and `OUTCOME_UNKNOWN` semantics.
- F2/F3/F5/F7-ii regression tests as compatibility tests.

## Reusable with modification

- `authority_keys.py`: evolve from helper functions into an approved, versioned closed registry with exact normalization, trigger coverage and tenant/resource scope rules.
- `resource_fences.authority_keys_json`: retain as K(A) storage, add participant/barrier/generation context and reject incomplete keys.
- `authority_generations`: retain as a finalization generation mechanism, but distinguish it from fencing epoch and barrier sequence.
- `publish_revocation`: adapt to `finish_revocation` semantics or retain only as a legacy A-1 migration operation; it cannot remain the hard-commit enforcement path.
- Gateway key collection and snapshot-before-validation ordering: retain, then add D1 soft-block and participant readiness checks.
- `_record_authority_change` hooks: route covered writes through coordinator capability or label them legacy/non-A2; prevent duplicate A-1 outbox rows for T2.
- v5 migration content: use as a historical compatibility input only after the owner selects the physical v4/v5/A2 lineage.

## Components conflicting with D1

- `RevocationPublisher.publish_pending()` as the primary revocation mechanism: it publishes after authority commit and therefore cannot provide D1’s barrier-before-hard-commit ordering.
- `authority_revocation_outbox` as the authoritative transition state: it has only pending/published, not intent/prepared/committed/finalized/aborting/aborted with participant acknowledgements.
- A-1’s documented residual window as an accepted security result: it is incompatible with unconditional A2.
- Any assumption that a final Gateway check plus asynchronous publication establishes A2.

## Components that must be replaced or supplemented

- Replace the A-1 outbox transition path with `revocation_intents`, keys, participants and coordinator state machine.
- Add resource `begin_revocation`, `finish_revocation`, `abort_revocation`, status and orphan-reconciliation interfaces.
- Add barrier rows and durable participant sequence witnesses.
- Add authenticated coordinator/participant calls for real adapters.
- Add participant registry and affected-resource discovery.
- Add A2 status/claim-level/divergence reporting.

## Tests required for the transition

- Preserve all corrected F2/F3/F5/F7-ii/F10 tests.
- Add D1 barrier-before-hard-commit races and mutation sequence witnesses.
- Add partial participant installation, lost acknowledgements, T2 ambiguity, finish ambiguity and abort tombstones.
- Add multiprocess and process-termination tests.
- Add migration v4/current and v5/candidate fixtures.
- Add participant scope completeness and direct-write classification tests.

## Conclusion

A-1 is a useful intermediate hardening layer and compatibility source. It is not A2. The authority-key, resource-generation, receipt, lease and SQLite concurrency work can be preserved, but the asynchronous outbox publication path must become legacy evidence or a compatibility/finalization component under D1, not the security linearization mechanism.
