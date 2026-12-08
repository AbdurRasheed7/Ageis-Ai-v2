# AegisAI v2 Decision Record — Stage 2 Contract Acceptance and Document Precedence

**Status:** APPROVED — owner decision record  
**The owner explicitly approved this record on 2026-12-08 as the authoritative owner decision record for SD-1a, SD-1b and SD-1c (see §9).**

**Decision date (owner, in conversation):** 2026-12-08  
**Record drafted:** 2026-12-08  
**Repository baseline inspected:** commit `6b073d7d1a25e5beeac4ed7311be5419965d3c05` (`master`), physical schema v4  
**Decision identifiers:** SD-1a, SD-1b, SD-1c  
**Supplements:** `docs/p0-decision-record-v0.2.md` and `docs/engineering-blueprint-v0.2-revised-draft.md`  
**Amends:** nothing. In particular, it does not amend MVP-OD-16 Option B (see §6.6).

---

## 1. Purpose

Before this record, no owner approval of the two Stage 2 documents could be found:

- The P0 Decision Record v0.2 and Blueprint v0.2 do not mention "Stage 2".
- The archive inventory (`docs/proposals/a2-d1-contract-package/09-archive-inventory.tsv`) lists only the P0 Decision Record v0.2 and Blueprint v0.2 (plus historical v0.1) as owner-approved. Every archived copy of the Stage 2 documents is classified "not determined".
- The phrase "accepted Stage 2 contracts" appears only in documents marked **PROPOSED — NOT APPROVED FOR IMPLEMENTATION**.
- The document-precedence ordering used to resolve conflicts also existed only in those proposed documents.

This record states, in writing, the owner's decisions on:

- the binding status of the two Stage 2 documents; and
- the precedence ordering to use when documents conflict.

## 2. Authority

- **Decision maker:** the project owner. The decisions were made explicitly in conversation on 2026-12-08, during a read-only audit of the baseline commit above.
- **Who drafted this record:** Claude Code, on the owner's instruction.
- **What the drafter did not do:** it made no decisions and selected no options beyond those the owner chose.
- **Relationship to P0:**
  - This record operates beneath the approved and frozen P0 Decision Record v0.2 and Blueprint v0.2.
  - It does not change any frozen P0 contract (P0 Decision Record §5).
  - If anything in this record conflicts with P0, P0 prevails, and the conflict must be raised for a new decision.

## 3. Decisions

### SD-1a — Audit-chain verifier accepted as a binding contract

`docs/stage2-audit-chain-verifier.md` is accepted as a **binding contract**, as written.

### SD-1b — Execution-boundary contract accepted as binding, with three carve-outs

`docs/stage2-execution-boundary-contract.md` is accepted as a **binding contract**, subject to these three explicit carve-outs:

1. **Assurance ordering remains unresolved (OD-11).**
   - The contract requires the Gateway to check credential "assurance". It does not define how assurance levels are ordered or compared.
   - This record does not approve any comparison rule, including the exact-string equality the current source uses (`src/aegisai/identity/models.py:110-113`).
   - The comparison rule remains open under canonical owner decision OD-11.
2. **The approver's tenant and environment must match the action's.**
   - The contract's list of required checks names the acting principal and the subject principal, including tenant and environment, but does not name the approver.
   - Under this carve-out, when an approval is required, the approver principal's tenant and environment must also equal the action's tenant and environment.
3. **The Stage 3 status statement approves nothing in Stage 3.**
   - The contract's status line says "the first Stage 3 document-store execution increment is implemented". That is a factual status note only.
   - It does not approve any Stage 3 rule for fences, leases or fencing epochs.
   - It does not approve Stage 3 R1, Stage 3 R2, the Stage 3 clarification or the A2 Rev2 draft.

### SD-1c — Document-precedence ordering adopted, with level 3 limited

The eight-level ordering in `docs/proposals/a2-d1-contract-package/PACKAGE_INDEX_AND_MANIFEST.md` (§ "Precedence") is adopted for resolving document conflicts:

1. Approved/frozen P0 Decision Record v0.2 and Blueprint v0.2, including PD-01–PD-12, D-01–D-09 and AC-01–AC-32.
2. Later owner-approved decision records, if separately evidenced.
3. Accepted Stage 2 contracts and their explicit limitations — **limited to exactly two documents:**
   - `docs/stage2-audit-chain-verifier.md` (SD-1a); and
   - `docs/stage2-execution-boundary-contract.md`, together with the SD-1b carve-outs.
4. Current source/tests as evidence of behavior, never as contract approval.
5. Proposed Stage 3 records and A2 Rev2.
6. Teammate 1 and Teammate 2 reviews as independent evidence/recommendations.
7. Claude's raw package and Astra's proposal files.
8. Raw conversation, presentations and project context.

Additional rules for applying this ordering:

- **Only the ordering is adopted.** The source document and every other file in the A2/D1 package remain **PROPOSED — NOT APPROVED FOR IMPLEMENTATION**.
- **Level 3 is not open-ended.** It covers no other document labeled "Stage 2", including `docs/stage2-resource-identity-amendment-proposal.md`, which remains **PENDING APPROVAL**.
- **Level 2 includes this record, once approved.**

## 4. Rationale

- **SD-1a:**
  - The audit-chain verifier explicitly keeps the frozen P0 claim (PD-06, D-09): SQLite provides internal tamper evidence only, not protection against a privileged database attacker.
  - It adds format and verification precision without changing any approved guarantee.
  - The source (`src/aegisai/storage/sqlite.py:1806-1992`) and tests (`tests/test_storage.py`) match it.
- **SD-1b:**
  - The execution-boundary contract states in detail the revalidation duty already required by Blueprint v0.2 §7.1 step 10 and §10.
  - Accepting it as written would have left three gaps:
    - an undefined assurance predicate;
    - no tenant/environment requirement for the approver;
    - a status sentence that could be misread as approving Stage 3.
  - The carve-outs close or isolate those gaps without deciding any open canonical owner decision.
- **SD-1c:**
  - Levels 1 and 4 protect the frozen P0 baseline.
  - They also prevent code or passing tests from being treated as contract approval.
  - Limiting level 3 to the two named documents prevents any other document from claiming level 3 authority merely because it is labeled "Stage 2".

## 5. Scope

**In scope:**

- the binding status of the two named Stage 2 documents; and
- the precedence ordering for document conflicts.

**Out of scope (see §7):**

- any implementation;
- any remediation;
- any other contract, proposal or owner decision.

## 6. Implications and consequences

### 6.1 F5 is now a breach of a binding contract

Before this record, finding F5 (approver tenant/environment not checked) was a review finding measured against proposed documents. Under SD-1b carve-out 2, it becomes a **breach of a binding contract** in the current source:

- **Gateway:** `src/aegisai/enforcement/gateway.py:626-636` checks that the approver is:
  - present and active;
  - recorded as `HUMAN` and actually of type `HUMAN`;
  - of a principal type eligible under the authority policy;
  - not the acting principal, the subject or the execution worker.

  It does not compare `approver.tenant_id` or `approver.environment` with the action's tenant and environment.
- **Eligibility predicate:** `human_approval_is_eligible()` in `src/aegisai/identity/models.py:129-154` performs no tenant or environment comparison either.
- **Tests:** no test exercises a cross-tenant or cross-environment approver.

This record identifies the breach. **It does not authorize a fix.** Remediation needs a separate, explicit owner authorization (see §8).

### 6.2 Audit-chain behavior is now contractual

- The v2 complete-envelope hash format, the `verify_chain()` status set, the treatment of legacy payload-only events (`LEGACY_FORMAT_UNVERIFIED`) and the "empty chain is valid but proves nothing" rule are binding.
- Changing any of them requires a new owner-approved decision record.

### 6.3 Execution-boundary duties are now contractual, with limits

- Fresh revalidation inside the claim transaction is binding, as is the rule that a persisted approval state alone is not authorization.
- Two further statements are binding:
  - that `persist_execution_attempt()` performs only persistence-bound checks; and
  - that distributed atomicity between SQLite and the resource store is not claimed.
- The current source performs the listed checks, with two exceptions:
  - the approver tenant/environment gap (§6.1); and
  - the assurance comparison, whose semantics remain unresolved under OD-11.

### 6.4 Unapproved behavior already in the code stays unapproved

- Under SD-1c level 4, implemented behavior is evidence only.
- The rejection of control and non-printing characters in resource identity (`src/aegisai/domain/value_objects.py:41-46`, with tests) implements part of `docs/stage2-resource-identity-amendment-proposal.md`. That proposal is still **PENDING APPROVAL**.
- That behavior therefore remains unapproved until the owner decides on that proposal.

### 6.5 Effect on other documents

- This record does not edit, relabel or supersede any other document.
- Every A2/D1 package document keeps its **PROPOSED — NOT APPROVED FOR IMPLEMENTATION** status.

### 6.6 Relationship to MVP-OD-16 Option B

**Two separate registers.** This project has two separate owner decision registers. Identifiers in one do not refer to the other.

- **MVP register:** MVP-OD-01 to MVP-OD-18, defined in *AegisAI v2 — Owner Decision Register v1*, dated 7 November 2026. Its "Identifier convention" paragraph states:
  - that it renames the MVP decisions in *Spec v1* (formerly numbered OD-01 to OD-15) to MVP-OD-01 to MVP-OD-15, and adds MVP-OD-16 to MVP-OD-18; and
  - that it does this because OD-01 to OD-27 are already used for the A2/D1 decisions (its erratum E-02).
- **A2/D1 register:** OD-01 to OD-27, in `docs/proposals/a2-d1-contract-package/CANONICAL_OWNER_DECISION_REGISTER.md`.

What this means for identifiers:

- **MVP-OD-16 is not OD-16.**
- **MVP-OD-16** is titled "Operation coverage and enforcement fidelity".
- **A2/D1 OD-16** asks which durability profile may be claimed.
- **In this record,** every reference to "OD-nn" means the A2/D1 register only.

**Evidence for MVP-OD-16 Option B.** The evidence has three parts, and they are distinct:

1. **Draft register (a document).**
   - *What it is:* *AegisAI v2 — Owner Decision Register v1* (`.docx`; reviewed copy SHA-256 `40207830acb5cc76937a62fe838d6977b4d7d4414725ba3519f139fe26f36cc6`).
   - *Its status line:* "DRAFT for Project Owner decision. Nothing in this register is an approved decision."
   - *Option B:* labeled "B. Hybrid [R]"; its "Recommended" field reads "Option B."
   - *In its §9 approval table:* the "Your decision" cell for row 6 (MVP-OD-16) is blank.
   - *What it proves:* that the decision and its wording exist. It is not, by itself, an approval.
2. **Explicit owner approval in conversation.**
   - *What it is:* the owner explicitly approved Option B in conversation on 7 November 2026 ("yes im good with option B").
   - *Recording:* the owner also states that a later decision summary recorded Option B as the approved direction.
   - *Verification:* the drafter has seen neither that conversation nor that summary.
3. **Signed final approval record (not located).**
   - No separate, signed, final approval record for MVP-OD-16 has been located.
   - The register's own approval column does not serve as one, because it is blank.

**Option B, as worded in the register.** Option B is preserved exactly:

- **Writes:** writes run through the existing Gateway.
- **Reads and exports:** reads and the external export go through an experimental, decision-gated wrapper.
- **Fidelity:** reads and exports are **evaluation-gated, not execution-enforced**. The register spells this out: "no execution-time revalidation, no fence".
- **Labelling:** results must label each action "execution-enforced" or "evaluation-gated".

**Effect of this record on Option B.** This record does not revoke, amend or silently supersede MVP-OD-16 Option B. In particular:

- **SD-1b** makes the Gateway's revalidation duties binding only for executions that pass through the Gateway. It does not extend execution enforcement to reads or exports.
- **SD-1b** does not allow any read or export path to be described as execution-enforced because a decision or evaluation result exists.
- **SD-1c** does not lower MVP-OD-16 Option B in precedence, and it does not take its place.

**Decision authority versus documentary placement.** Two questions are kept separate here:

- **Is the decision made and in force?**
  - Yes. The owner explicitly approved MVP-OD-16 Option B in conversation on 7 November 2026.
  - That is an owner decision. This record does not downgrade, revoke or reinterpret it.
- **Where does its written evidence sit in the SD-1c hierarchy?**
  - The available evidence of the decision is currently that conversational approval.
  - A conversation is not, by itself, a separate written decision record, so it does not on its own occupy level 2 ("later owner-approved decision records, if separately evidenced").
  - As a document, raw conversation is classified at level 8.
  - The draft register is not a level 2 record either: it marks itself as a draft, and its approval cell for MVP-OD-16 is blank.

**Conflict-resolution rule for MVP-OD-16 Option B.** The following rule governs how Option B relates to other documents:

1. **The decision remains an owner decision.** The owner's explicit conversational approval of MVP-OD-16 Option B on 7 November 2026 is an owner decision, and it remains one.
2. **Its evidence is classified at level 8.** For documentary precedence purposes only, the conversational evidence of that approval is classified at level 8 of the SD-1c hierarchy.
3. **Outranking is not revocation.** No document may silently revoke, amend or reinterpret Option B merely because it outranks that conversational evidence.
4. **Apparent conflicts are referred to the owner.**
   - If a higher-ranked written document appears to conflict with Option B, the conflict must be referred to the project owner for explicit resolution.
   - Claude or any other contributor must not automatically treat the higher-ranked document as authorization to change Option B.
   - Until the owner resolves the conflict, Option B stands as approved, with the boundaries stated above.
5. **A written record can memorialize the decision.**
   - A separately approved, written MVP-OD-16 decision record can memorialize the existing decision and establish its level 2 documentary status.
   - Such a record memorializes the decision; it does not create it.
   - It would need to restate the Option B boundaries above exactly.

**Source observations.**

- **The inspected commit** contains no read or export wrapper and no read or export path.
- **The register's evidence** came from a different source snapshot: commit `8951901`, plus the corrected candidate.
  - Its line references therefore do not match this baseline. For example, it cites the unsupported-operation check at `gateway.py` line 640, which is at line 534 at the inspected commit.
- **The underlying fact matches:** the Gateway executes only `update_document`.
- **Status of these observations:** they are factual and change nothing in MVP-OD-16.

## 7. Explicit non-approvals

This record does **not** approve, authorize or imply approval of any of the following:

1. **A2/D1:** its design, contract amendment, coordinator, barriers, participant registry, authority-key registry or schema additions; nor any implementation of them.
2. **Stage 3:** any Stage 3 contract or implementation, including the R1, R2 and clarification documents, the A2 Rev2 draft, and any fence, lease, fencing-epoch, dispatch or receipt rule beyond what the current source does as evidence.
3. **The archived corrected candidate:** `omnirush_ai_corrected.zip`, its physical schema v5, its A-1 authority-generation/outbox design, its `authority_keys.py` or `revocation.py`, or its 54 correction tests. None may be merged into this repository on the basis of this record.
4. **Unresolved owner decisions:** any of the 27 canonical owner decisions OD-01–OD-27. OD-11 is explicitly left open by SD-1b carve-out 1.
5. **Pending proposals:** `docs/stage2-resource-identity-amendment-proposal.md`.
6. **Changes to P0:** any change to the P0 Decision Record v0.2 or Blueprint v0.2, which remain unchanged and frozen.
7. **Work of any kind:** any code, test, schema, migration or configuration change, including remediation of F5.
8. **Changes to the MVP register:** any revocation, amendment or reinterpretation of MVP-OD-16 Option B or any other MVP-OD decision (§6.6). Nor does this record classify any read or export path as execution-enforced.

## 8. Unresolved matters

- **F5 remediation:** whether it falls within the existing P1 authorization or needs a separate implementation authorization.
- **OD-11:** how assurance levels are ordered and compared.
- **Resource-identity amendment:** approve or reject `docs/stage2-resource-identity-amendment-proposal.md`, given that it is already partly implemented (§6.4).
- **PD-05 / D-05 interpretation:** whether rejecting stale pending approvals lazily, by authorization-binding hash at replay and execution, satisfies the requirement that pending approvals be invalidated, or whether they must be actively moved to `INVALIDATED`.
- **Findings still present in the current source:** F1, F2, F3, F7-ii, F9 and F10. Fixes exist only in the unapproved archived candidate. Their disposition depends on OD-27 and related decisions.
- **Remaining canonical owner decisions:** OD-01 to OD-27 in the A2/D1 register, other than as stated above.
- **Signed approval record for MVP-OD-16 Option B:** the register itself has been identified (§6.6). Still to be located or produced:
  - a separate, signed, final approval record of the owner's 7 November 2026 approval of Option B; and
  - the later decision summary.

  Until a separately approved written record exists, Option B has no level 2 documentary status. The decision itself stands on the owner's explicit conversational approval (§6.6).
- **Missing approved P1 capabilities:** the authenticated principal resolver (PD-12, D-01), the approval-decision workflow, the API endpoints and the SDK.

## 9. Approval

| Field | Value |
|---|---|
| Owner approval | **Approved** |
| Approved by | Project owner |
| Approval date | 2026-12-08 |
| Notes | The owner explicitly approved this record in conversation on 2026-12-08 as the authoritative owner decision record for SD-1a, SD-1b and SD-1c. With that approval it is a level 2 record under SD-1c. The approval covers only what this record states; it authorizes nothing listed in §7. |
