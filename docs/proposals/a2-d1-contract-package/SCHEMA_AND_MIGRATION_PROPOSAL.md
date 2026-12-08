# Proposed Schema and Migration Proposal — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Evidence lineage

The current workspace `src/aegisai/storage/sqlite.py` reports `SCHEMA_VERSION = 4`. The archived corrected candidate source reports `SCHEMA_VERSION = 5` and contains an authority-revocation outbox/generation extension. These are different source snapshots; neither makes v5 an approved baseline for the current workspace.

The A2 raw proposal describes further logical entities sometimes labelled “v6”. That label is not a physical schema fact. No physical A2 migration exists in the current workspace or supplied approved baseline. The owner must approve the logical-to-physical lineage under OD-15 and OD-26 before implementation:

- **Path A:** current v4 → reproduce/approve the candidate v5 migration → an owner-selected physical A2 version;
- **Path B:** current v4 → one combined physical migration for the logical A2 additions with explicit compatibility/backfill;
- **Path C:** another owner-approved numbering path.

The proposal must not call a logical A2 stage an existing physical schema.

## 2. Proposed control-plane additions

`revocation_intents`, `revocation_intent_keys`, `revocation_participants`, participant registry/configuration, claim/durability metadata and approval-time evidence fields are proposed. Intent state is `INTENT`, `PREPARED`, `COMMITTED`, `FINALIZED`, `ABORTING`, `ABORTED`, with row-version CAS and atomic transition audit.

The archived v5 outbox remains compatibility evidence only. Legacy commit-then-publish rows are labelled non-A2 and must not be silently converted into D1 evidence.

## 3. Proposed resource additions

`authority_barriers`, `revocation_decisions`, participant sequence evidence, fence K(A), authority-generation snapshots and receipt sequence/binding fields. The current mock has no versioned migration framework; additive initialization is not equivalent to a deployment migration plan.

## 4. Upgrade paths

| Starting point | Status | Required treatment |
|---|---|---|
| Current workspace v4 | Actual current baseline | Owner must choose v4→A2 physical path; preserve v4 history and test rollback |
| Archived candidate v5 | Historical candidate only | Treat outbox/generation rows as provisional legacy input; do not assume current code can open it safely |
| Populated v4/v5 with historical execution rows | Required compatibility case | Preserve rows; mark incomplete/unverifiable rows non-claimable |
| Database newer than running code | Current framework risk | Add explicit startup refusal; current code’s migration loop does not prove refusal |
| Restored older snapshot | Unsupported until reconciliation | Reconcile orphan barriers/intents and void A2 claim before resuming |

## 5. Migration transaction and failure behavior

The approved migration design must use the existing transactional migration mechanism, but no A2 migration has been implemented or tested. It must validate row counts, payload relationships, uniqueness, audit-chain continuity, participant/fence readiness and legacy labels before recording the new version. Malformed backfill must rollback; no invented approval, token, lease, authority key or outcome is permitted.

Crash/restart safety requires process-level migration interruption tests. A database reopen test alone does not establish process-crash or power-loss durability.

## 6. Downgrade and mixed-version policy

No down-migration is proposed. Restoring a backup is not a safe downgrade while barriers or authority generations may have advanced. Mixed-version operation cannot report A2. Older code must fail fast against a newer A2 database; this is a required acceptance criterion, not current behavior.

## 7. Schema blockers

Physical version numbering (OD-15), logical additions/backfill and lineage (OD-26), approval evidence migration, legacy outbox mapping, empty-key fence handling, newer-schema startup refusal, durability profile and participant registry persistence remain unresolved. No physical version is justified merely by the existence of a draft.
