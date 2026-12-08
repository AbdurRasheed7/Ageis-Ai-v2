# Proposed Implementation Preservation Matrix

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

| Corrected component | Preserve | Modify | Replace/retire | A2/D1 reason | Required regression |
|---|---|---|---|---|---|
| `domain/authority_keys.py` | Key categories and helper intent | Closed/versioned registry, normalization, trigger map | None | Needed for K(A)/K(R) completeness | Key coverage/tenant tests |
| `enforcement/revocation.py` | Stable revocation IDs and idempotent resource publication concept | Convert to coordinator/resolver calls and status | `publish_pending` as hard-commit path | A-1 publication is post-commit | Lost ack/recovery tests |
| `document_store.authority_generations` | Per-key generation storage | Bind to barrier/finalization semantics | None if aligned | Generation remains useful after barrier | Stale snapshot tests |
| `document_store.resource_fences` | Fence, token, lease and authority-key storage | Add participant/barrier/sequence/auth context | None | Resource boundary remains load-bearing | Token/epoch/barrier tests |
| `document_store.apply_update` | CAS, receipt atomicity, token binding, clock | Add barrier check and key completeness | No | Prevent post-barrier mutation | Ordering witness |
| `RevocationPublisher` | Legacy migration/pending evidence | Legacy-only adapter or finalization helper | Primary A-1 path | Must not define A2 commit | Legacy-label tests |
| `gateway.py` key collection | Existing fact enumeration | Approved registry, participant lookup, soft block | Inline best-effort publication | D1 controls commit ordering | Claim/soft-block tests |
| `gateway.py` snapshot ordering | Snapshot before final validation | Integrate generation/barrier evidence | None | Preserves stale snapshot defense | Mutation-order test |
| `sqlite.py` transaction lock | Per-instance thread safety | Integrate coordinator capability and migration | None | Reusable persistence primitive | Thread/MP tests |
| `sqlite.py` v5 outbox | Historical compatibility evidence | Label/migrate under approved lineage | A2 authority source | v5 is not approved current baseline | v4/v5 migration tests |
| Approval validation | Current execution checks | Authenticated workflow/evidence if in scope | Fixture-only approval acceptance | Teammate 2 requirements | Approval transaction tests |
| 54 correction tests | F2/F3/F5/F7-ii/F10 and resource regressions | Adapt to D1 state/claim semantics | None | Preserve corrected behavior | Full regression + mutations |
| F1 residual-window test | Evidence of A-1 limit | Reframe as non-A2 legacy test | Do not delete history | Prevents overclaim | A-1/A2 distinction |
