# Evidence Map and Document Precedence

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

| Source | Version/date | Approval status | Authority/precedence | Relevant material | Missing/conflicting evidence |
|---|---|---|---|---|---|
| `docs/p0-decision-record-v0.2.md` | 2026-10-24, v0.2 | Approved/frozen | Highest | PD-01–PD-12, D-01–D-09, freeze conditions | Does not define A2 coordinator/barrier protocol |
| `docs/engineering-blueprint-v0.2-revised-draft.md` | 2026-10-24, v0.2 | Approved baseline/frozen | Highest with P0 | trust zones, Gateway, approval, reconciliation, AC-01–AC-32, no distributed atomicity | A2-specific participant/key semantics absent |
| Stage 3 R1 `Pasted text(20261026-155258).txt` | 2026-10-26 final revision | Proposed, implementation unauthorized | Proposed contract history | claim/dispatch, identity, approval freshness, fencing, safe-retry proposal | Conflicts with later R2 on epoch/dispatch semantics |
| Stage 3 R2 `Pasted text(20261026-160334).txt` | 2026-10-26 final contract revision | Proposed, implementation unauthorized | Later proposed history | resource fencing, recovery, epoch advancement, receipt semantics | Does not define A2 D1 barrier/coordinator |
| Stage 3 clarification `Pasted text(20261026-160702).txt` | 2026-10-26 | Proposed clarification | Later proposed history | token-specific revocation and independent active-token semantics | Conflicts with R2 epoch supersession |
| `Stage3_Contract_Amendment_A2_Rev2_uploaded_copy.txt` | uploaded 2026-10-26; ends §14.6 | Proposed/incomplete | Latest supplied A2 draft | D1 state machine, participant, outage, enforcement and compatibility draft | §15–§18/annex/package companions absent in this file |
| Claude raw package `09_RAW.../Pasted text(1).txt` | 2026-10-29-era material | Proposed design only | Drafting input | alternatives, F1–F12 register, D1 recommendation, schema/work breakdown | Explicitly says no implementation/testing; owner decisions open |
| Teammate 1 review | `05_REVIEW_SUPPLEMENTS/Teammate1_Additive_Security_Review.md` | Independent read-only review | Evidence/recommendation | A2 ordering, barriers, participant scope, durability, outbox, F1–F12 | Proposed details not owner-approved; no A2 implementation evidence |
| Teammate 2 review | `05_REVIEW_SUPPLEMENTS/Teammate2_Approval_Security_Review.md` | Independent read-only review | Evidence/recommendation | authenticated approval, evidence, tenant/environment, transaction integration | Endpoint/workflow absent from source; recommendations need owner decisions |
| Current workspace `src/aegisai/storage/sqlite.py` | current working tree | Implementation evidence | Below contracts | `SCHEMA_VERSION = 4`, current repositories/transactions | No A2 intents/barriers/coordinator; not executed in this audit |
| Current workspace `src/aegisai/enforcement/gateway.py` | current working tree | Implementation evidence | Below contracts | Gateway freshness, claims, recovery, no D1 barrier | Resource-side authority revocation is not linked to control-plane writes |
| Archived candidate source `8b4ffd7f...` | candidate-1 nested ZIP | Historical implementation evidence | Below current workspace | `SCHEMA_VERSION = 5`, authority generations/outbox/publisher | Not current workspace; not an approved contract; not executed here |
| Current tests and historical reports | current `tests/`, prior reports | Test evidence only | Below contracts | Stage 3 correction and resource regressions | No test proves A2; historical counts were not rerun for this audit |

## Archive limitations

The supplied archive contains no owner-approved A2 contract, no approved physical v5 migration or logical-A2 lineage decision, no authenticated approval endpoint implementation, and no production resource adapter evidence. The “07_TESTS_AND_EVIDENCE” outer directory is not a substitute for a current executable evidence record; relevant historical evidence is in nested archives and reports.
