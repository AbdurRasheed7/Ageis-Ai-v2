# AegisAI v2 Decision Record — M1 Authentication Foundation (T01, T02, T03)

**Status:** OWNER-APPROVED — owner decision record  
**The owner approved the content and structure of this record on 2026-12-09 (IST), with the acceptance-date corrections in §9 (see §12, "Approval").**  
**Record identifier:** ACC-Q1 (the owner approved creating this record before the first M1 commit)  
**Record drafted:** 2026-12-09  
**Repository baseline inspected:** commit `a10a122` (`master`), with the M1 and F10 working-tree changes listed in §10 not yet committed  
**Decision identifiers recorded:** Q-03 (T01); T02-Q01 to T02-Q11; T03-Q01 to T03-Q10; ACC-Q1  
**Supplements:** `docs/p0-decision-record-v0.2.md` (PD-12, D-01) and `docs/decision-record-stage2-acceptance.md` (SD-1c precedence)  
**Amends:** nothing.

---

## 1. Purpose

This record writes down, in one place, the owner's decisions and acceptance status for the M1 authentication foundation:

- **T01** — secret primitives;
- **T02** — development API-key authentication;
- **T03** — development credential provisioning helper.

It also notes the separately accepted **F10** storage transaction remediation, because T03's atomicity depends on it (§7).

Before this record, the evidence for these decisions was the owner's instructions in conversation (SD-1c level 8). With the owner's approval on 2026-12-09, this record is a later owner-approved decision record (SD-1c level 2) for the decisions it states, and only for those.

## 2. Authority and how to read this record

- **Decision maker:** the project owner. Every decision below was made by the owner in conversation on the dates given in §9.
- **Who drafted this record:** Claude Code, on the owner's instruction.
- **What the drafter did not do:** it made no decisions and selected no options beyond those the owner chose.
- **Relationship to P0:** this record operates beneath the approved and frozen P0 Decision Record v0.2 and Blueprint v0.2. If anything here conflicts with P0, P0 prevails, and the conflict must be raised for a new decision.

This record keeps five categories apart. Each statement below belongs to exactly one of them:

| Category | Meaning | Source |
|---|---|---|
| **Owner-approved decision** | A choice the owner explicitly made. | Owner instructions in conversation |
| **Implemented behavior** | What the code does. | Source files and tests (§10) |
| **Owner acceptance** | The owner's statement that a completed task is accepted. | Owner instructions in conversation (§9) |
| **Known limitation** | A documented weakness that the owner has accepted or that remains open. | Review findings (§8) |
| **Unresolved decision** | A question no owner decision answers yet. | §8, §12 |

**Code and passing tests are evidence of implementation, not authorization** (SD-1c level 4). Where this record describes implemented behavior that no owner decision required, it says so. Such behavior does not become an owner requirement by being written here.

## 3. Boundary: development-only authentication

- P0 PD-12 and D-01 approve API keys behind a pluggable principal resolver **for initial standalone development only**, not as a production authentication guarantee.
- T01, T02 and T03 implement that development-only mechanism. Nothing in this record:
  - claims that M1 authentication is production-ready;
  - authorizes production deployment or production use of these credentials;
  - selects or defers a production authentication mechanism (OIDC/JWT remains a later choice under D-01).
- T02-Q03 records a **requirement** that the future API integration task refuse to start in production. That refusal is **not implemented** in T01–T03 (§12).

## 4. T01 — Secret primitives

### 4.1 Owner-approved decisions

| ID | Decision (owner's wording) |
|---|---|
| Q-03 | "Select versioned salted SHA-256 using 256-bit cryptographically random API-key secrets, a unique random salt per credential, and `hmac.compare_digest()` for verification." |
| T01 documentation correction | Keep the dummy comparison for malformed inputs, and describe it "accurately as reducing obvious timing differences, not eliminating timing side channels." |
| T01 filename | Keep `src/aegisai/identity/secrets.py`. |

The module refers to Q-03 as "M1-Q-03"; both names mean the same decision.

### 4.2 Implemented behavior

- **Secret generation:** `generate_secret()` returns 32 bytes (256 bits) from Python's `secrets` module, as unpadded URL-safe base64 (43 characters).
- **Stored hash format:** `sha256-salted$v1$<salt: 64 lowercase hex>$<digest: 64 lowercase hex>`, where `digest = SHA-256(domain-separation prefix || salt || secret bytes)`.
- **Salt:** a fresh 32-byte random salt per call to `hash_secret()`.
- **Input restriction:** `hash_secret()` accepts only secrets in the exact form `generate_secret()` produces. A fast hash is acceptable only because secrets are high-entropy random values.
- **Verification:** `verify_secret()` fails closed: malformed secrets or stored hashes (including legacy placeholder values) return `False` and never raise. The final match uses `hmac.compare_digest`.
- **No secret disclosure:** no function other than `generate_secret()` returns secret material or places it in an exception message.

### 4.3 Timing: what is and is not claimed

- `hmac.compare_digest` compares the final digests without an early exit.
- For malformed input, a dummy digest and comparison are still computed. This **reduces obvious timing differences** between malformed and well-formed input.
- **The operation as a whole is not constant-time.** Parsing, validation and branching take different paths, so timing side channels are reduced, not eliminated. No component of M1 authentication may be described as constant-time.

### 4.4 Evidence

- Implementation: `src/aegisai/identity/secrets.py`
- Tests: `tests/test_credential_secrets.py`

### 4.5 Acceptance

Accepted by the owner (§9). T01 is frozen: "Do not modify T01 or T02 after acceptance."

## 5. T02 — Development API-key authentication

### 5.1 Owner-approved decisions

| ID | Decision |
|---|---|
| T02-Q01 | Token format `aegis_dev_<credential_id>.<secret>`, presented as `Authorization: Bearer aegis_dev_<credential_id>.<secret>`. |
| T02-Q02 | Only `AGENT_SERVICE` credentials are accepted. |
| T02-Q03 | Mandatory non-production environment allowlist. Record the requirement for a production startup refusal in the future API integration task. |
| T02-Q04 | No persisted authentication-failure audit events. Redacted application logging is permitted; never log secrets, tokens or Authorization headers. |
| T02-Q05 | A distinct `AuthenticationUnavailable` for storage failures. |
| T02-Q06 | Implement in `src/aegisai/application/authentication.py`. |
| T02-Q07 | Reuse `TrustedClock` and `SystemTrustedClock`. |
| T02-Q08 | Follow existing payload-based status semantics; no storage changes. |
| T02-Q09 | `HUMAN_INTERACTIVE` credentials cannot authenticate through static API keys. |
| T02-Q10 | Credential provisioning is outside T02. |
| T02-Q11 | "Strengthened Option A": a mandatory, explicit, exact-match environment allowlist, with these constraints: |
| | 1. a non-empty `frozenset[str]` allowlist is required; |
| | 2. `production` and `prod` are rejected, case-insensitively, during configuration validation; |
| | 3. for this initial implementation, the only permitted environment is `sandbox`; |
| | 4. unknown environments are not accepted merely because they are not named `production`; |
| | 5. adding another environment requires separate owner approval; |
| | 6. environment comparisons remain exact and case-sensitive. |

Two further owner requirements accompanied T02-Q01 to Q10:

- Inspect and enumerate every environment value; never assume `sandbox` is the only environment. (In the repository, a principal's environment is a free-form string, not an enum; see `src/aegisai/identity/models.py`.)
- Preserve transaction ordering: the resolver must complete its read transaction before `EvaluationService.evaluate()` starts.

The owner's implementation authorization also required: never log credentials, secrets, tokens, hashes or Authorization headers; do not claim the implementation is constant-time.

### 5.2 Implemented behavior

- **Public interface:** `PrincipalResolver` protocol; `DevelopmentApiKeyResolver`; immutable `AuthenticatedCaller` (the stored `Principal` and the `credential_id`, with no secret or hash).
- **Exceptions:** `AuthenticationError` (base), `AuthenticationRequired` (missing header), `AuthenticationInvalid` (every credential or principal failure), `AuthenticationUnavailable` (storage failures, corrupt records, an untrusted clock). All messages are fixed text.
- **Header parsing:** at most 512 characters, ASCII only, exact `Bearer ` prefix, credential ID matching `[A-Za-z0-9_-]{1,128}`, exactly one `.` separator.
- **Checks, in order:** credential lookup; T01 secret verification (a precomputed dummy hash is used for unknown credential IDs); credential ID match; credential type is `AGENT_SERVICE`; credential is active under existing status and expiry semantics; principal exists and is active; principal ID matches the credential; principal environment is in the configured allowlist.
- **Allowlist constant:** `PERMITTED_DEVELOPMENT_ENVIRONMENTS = frozenset({"sandbox"})`.
- **Transactions:** `resolve()` opens one short read transaction, closes it, and only then makes decisions.
- **Nothing is written, logged or audited** by the resolver.

**Not implemented (see §8.1):** the resolver does not check `Principal.principal_type`.

### 5.3 Evidence

- Implementation: `src/aegisai/application/authentication.py`
- Tests: `tests/test_authentication.py`

### 5.4 Acceptance

Accepted by the owner (§9). T02 is frozen. The owner's recorded acceptance facts included: 289 tests passing at that time; Ruff passing; T01 hashes unchanged; T02 changes limited to the two authorized files; no tracked files modified; no commits or pushes.

## 6. T03 — Development credential provisioning helper

### 6.1 Owner-approved decisions

| ID | Decision |
|---|---|
| T03-Q01 | Class-based `DevelopmentCredentialIssuer`. |
| T03-Q02 | Reuse the public `PERMITTED_DEVELOPMENT_ENVIRONMENTS` constant, but implement validation independently. Do not import T02's private `_validated_allowlist`. |
| T03-Q03 | Permit only AGENT and SERVICE principal types. |
| T03-Q04 | Mandatory TTL, maximum 30 days. |
| T03-Q05 | Require explicit, non-empty scopes. |
| T03-Q06 | Credential ID format `devcred_<uuid4.hex>`. |
| T03-Q07 | No persisted issuance audit event in T03. |
| T03-Q08 | Fixed rejection messages per reason; never expose secrets. |
| T03-Q09 | Frozen dataclass with the token excluded from `repr`. |
| T03-Q10 | Revocation and rotation helpers are out of scope. |

The owner's T03 authorization also required:

- store only the salted secret hash; return the plaintext token once; never log it or expose it through exceptions or `repr`;
- validate the principal's existence, active status, type and exact permitted environment;
- use one transaction for principal validation and credential insertion;
- fail closed on persistence errors and never return a token when persistence fails;
- reject invalid TTLs and scopes before database I/O;
- keep rejection distinct from storage unavailability;
- do not claim constant-time behavior;
- **do not silently fix T02's principal-type limitation; document it as unresolved;**
- add no audit event and no production-readiness claim.

The owner later authorized a narrow remediation of three findings from the first T03 security review (allowlist subclass bypass, TTL subclass bypass, and classification of a corrupt principal record as unavailable). That remediation did not change any T03-Q decision.

### 6.2 Implemented behavior

- **Issuer:** `DevelopmentCredentialIssuer(database, *, allowed_environments, clock=None)`; `issue(principal_id, *, ttl, scopes) -> IssuedDevelopmentCredential`.
- **Allowlist validation (Q02):** T03's own validator requires an exact `frozenset` of exact `str` values, non-empty, rejects `production`/`prod` case-insensitively, and accepts only members of `PERMITTED_DEVELOPMENT_ENVIRONMENTS`. It shares a name with T02's private function but is a separate implementation and is not imported from T02. It is stricter than T02's on subclasses.
- **TTL (Q04):** exact `timedelta`, greater than zero, at most 30 days; checked before any I/O.
- **Scopes (Q05):** a non-empty `frozenset` of non-empty strings; checked before any I/O. Wildcard scopes are rejected by the existing `Credential` model.
- **Credential ID and token (Q06):** `devcred_<uuid4().hex>`; the returned token is `aegis_dev_<credential_id>.<secret>`, which T02 accepts.
- **Secret handling:** the secret comes from T01 `generate_secret()`; only `hash_secret(secret)` is stored.
- **Transaction:** principal lookup, an integrity check (stored principal ID equals the requested ID), eligibility checks and the credential insert run in one database transaction. No exception is raised inside it. Rejections and failures are raised after it closes; the token is returned only after a successful commit.
- **Rejections (Q08):** `ProvisioningRejected` with a fixed `RejectionReason`: principal not found; principal inactive; principal type not permitted; environment not permitted. Storage failures, corrupt records and an untrusted clock raise `ProvisioningUnavailable` (fixed text; storage errors are raised without their original cause attached).
- **Result (Q09):** frozen dataclass `IssuedDevelopmentCredential` with `credential_id`, `principal_id`, `expires_at` and `token` (`repr=False`).
- **No audit or logging (Q07):** nothing is written except the credential, and nothing is logged.
- **No revocation or rotation helpers (Q10).**
- **Caller obligation:** `issue()` must not be called inside an open transaction. If it is, it fails closed as unavailable (§7).

### 6.3 Evidence

- Implementation: `src/aegisai/application/provisioning.py`
- Tests: `tests/test_provisioning.py`

### 6.4 Acceptance

**Accepted with documented limitations** (§8, §9). The limitations are recorded in §8; accepting T03 did not resolve or close any of them.

## 7. F10 — Storage transaction integrity (separate dependency)

F10 is **not** an M1 authentication decision. It was investigated, authorized ("Authorise A + C", Option A + C), corrected in a narrow follow-up (including the "section 7" correction) and accepted **separately** by the owner. This record neither merges that acceptance into the authentication decisions nor changes F10's accepted scope.

It is recorded here only because T03's atomicity guarantee depends on it:

- `SQLiteDatabase.transaction()` serializes transactions on one instance with a per-instance lock, so a competing transaction cannot roll back, commit or absorb T03's work.
- A nested transaction on the same instance is rejected with `NestedTransactionError` before the connection is touched, so the outer transaction is left intact. T03 and T02 report this as unavailable.
- Evidence includes `test_credential_issuance_token_always_has_a_stored_credential` and `test_nested_resolver_call_fails_closed_without_destroying_outer` in `tests/test_storage_transactions.py`.

F10 files: `src/aegisai/storage/sqlite.py`, `src/aegisai/storage/errors.py`, `tests/test_storage_transactions.py`. F10's own documented limitations that matter for authentication are listed in §8.5.

## 8. Known limitations and unresolved issues

### 8.1 MEDIUM-2 — T02 does not re-check principal type (OPEN)

- **What:** `DevelopmentApiKeyResolver.resolve()` checks the credential type, the principal's existence, active status, ID and environment, but **not** `Principal.principal_type`.
- **Consequence:** a principal that is AGENT or SERVICE when T03 issues its credential, and is later changed to HUMAN or ADMINISTRATOR (for example through the principals repository's `compare_and_set`), **continues to authenticate** with its existing development credential. The returned caller reports the new type. This was reproduced during the T03 final acceptance review.
- **Impact noted in review:**
  - policy evaluation receives the stored principal's type (`src/aegisai/application/evaluation.py`), so a rule keyed on principal type could treat an API-key caller as HUMAN or ADMINISTRATOR;
  - the Gateway's human-approval path still requires an approver credential of type `HUMAN_INTERACTIVE` (`src/aegisai/enforcement/gateway.py`, `src/aegisai/domain/policies.py`), which an `AGENT_SERVICE` key is not;
  - changing a principal's type requires storage write access, and every T03 credential expires within 30 days.
- **T03 does not close it.** T03's AGENT/SERVICE restriction governs issuance only. It does not cover type changes after issuance or credentials inserted by other means.
- **Status:** **unresolved.** Any change to T02 requires a **separate owner decision and explicit implementation authorization**, because T02 is accepted and frozen. A remediation (for example, a principal-type check in `resolve()`) has been suggested in review only; **this record does not approve it** or any other remediation.
- **Test gap:** no test documents this behavior.

### 8.2 Scope contents are not normalized beyond T03-Q05

T03-Q05 requires explicit, non-empty scopes, and the implementation complies. The implementation does **not** reject leading or trailing whitespace, whitespace-only scopes, embedded NUL or newline characters, very long scopes, very large scope sets, or `frozenset` subclasses. No owner decision requires rejecting them; any stricter rule would need a new owner decision. (Final-review finding LOW-1.)

### 8.3 Plaintext secret of a never-stored credential may remain in traceback locals

After `issue()` raises a rejection or an unavailable error, the generated plaintext secret is still a local variable in the `issue()` frame attached to the exception. A crash reporter or debugger that captures local variables could display it. That credential was never stored, so the secret cannot authenticate. (Final-review finding I-1.)

### 8.4 T03 test gaps identified in the final acceptance review

- No test documents MEDIUM-2 (principal type or status changed after issuance).
- The invalid-`principal_id` test passes even with T03's own check removed, because the `Credential` model rejects the same values; behavior is still rejected before I/O (LOW-3).
- Using `uuid1` instead of `uuid4` would pass every test; the randomness source is confirmed only by reading the code (I-4).
- The T03 nested-transaction test does not assert that the outer transaction survives; the F10 tests cover this for T02, not for T03 (I-5).
- Several checks (for example the inactive-principal check) are each caught by only one test.

Other final-review observations, recorded for completeness and not owner requirements:

- A clock that raises, or returns a non-`datetime`, propagates its own exception instead of `ProvisioningUnavailable`. This happens before any I/O and before a secret is generated (LOW-2).
- A `str`-subclass `principal_id` is accepted and returned with its subclass type (I-2).
- A wildcard scope is reported through the model's validation error, which echoes the caller's scope input; no secret is involved (I-3).

### 8.5 F10 limitations relevant to authentication

These are F10's own documented limitations (`SQLiteDatabase` docstring in `src/aegisai/storage/sqlite.py`). They are listed here for their effect on authentication only; this record does not change them.

- **Caller obligations, not enforced:** repository handles and the connection must not escape the `with` block, and raw `BEGIN`, `COMMIT` or `ROLLBACK` must not be issued. Breaking these voids the transaction guarantees T03 relies on.
- **No nesting:** `resolve()` and `issue()` must be called outside any open transaction on the same database instance; otherwise they fail closed as unavailable.
- **Cross-thread exit:** a transaction context exited on a thread that did not enter it is rolled back and reported, but the lock stays held and the database instance may remain unusable ("database busy") for every later caller, including authentication and provisioning. Nothing recovers the lock. A context abandoned and cleaned up on another thread by garbage collection is not tested.
- **Waiting:** a caller may wait up to about twice `busy_timeout_ms` before receiving a storage error, which T02 and T03 report as unavailable.
- **Async:** a transaction must not be held across an `await`.
- **Implementation detail:** lock-ownership checks use the private `RLock._is_owned()` API.

## 9. Acceptance record

All dates are in IST (UTC+05:30). The owner confirmed the acceptance dates for T01, T02, T03 and F10 when approving this record on 2026-12-09.

| Item | Owner decision or acceptance | Date | Notes |
|---|---|---|---|
| Q-03 (T01 algorithm) | Approved | 2026-12-08 | |
| T01 | Accepted (approved "with the documentation correction") | 2026-12-08 | Acceptance date confirmed by the owner. The correction (timing wording) is present in `secrets.py`. |
| T02-Q01 to Q10 | Approved | 2026-12-08 | |
| T02-Q11 | Approved (in the T02 implementation authorization) | 2026-12-09 | |
| T02 | Accepted | 2026-12-09 | Acceptance date confirmed by the owner. |
| T03-Q01 to Q10, ACC-Q1 | Approved ("all recommended decisions") | 2026-12-09 | ACC-Q1 is the decision to create this record before the first M1 commit. |
| T03 | Accepted with documented limitations | 2026-12-09 | Acceptance date confirmed by the owner. The limitations in §8 remain in force. |
| F10 Option A + C | Authorized, then accepted separately (including the section 7 corrections) | 2026-12-09 | Acceptance date confirmed by the owner. A separate acceptance, recorded here only as a dependency (§7). |

Acceptance-time SHA-256 file hashes were recorded in the owner's instructions and review reports in conversation. They are not repeated here, following the convention of the existing decision records.

## 10. Implementation and documentation references

| Area | Files |
|---|---|
| T01 | `src/aegisai/identity/secrets.py`; `tests/test_credential_secrets.py` |
| T02 | `src/aegisai/application/authentication.py`; `tests/test_authentication.py` |
| T03 | `src/aegisai/application/provisioning.py`; `tests/test_provisioning.py` |
| F10 (separate) | `src/aegisai/storage/sqlite.py`; `src/aegisai/storage/errors.py`; `tests/test_storage_transactions.py` |
| Models used | `src/aegisai/identity/models.py`; `src/aegisai/domain/enums.py` |
| MEDIUM-2 context | `src/aegisai/application/evaluation.py`; `src/aegisai/enforcement/gateway.py`; `src/aegisai/domain/policies.py` |
| Authoritative documents | `docs/p0-decision-record-v0.2.md` (PD-12, D-01); `docs/engineering-blueprint-v0.2-revised-draft.md`; `docs/decision-record-stage2-acceptance.md` (SD-1c) |

At the time of drafting, the M1 files and `tests/test_storage_transactions.py` are untracked, and `sqlite.py` and `errors.py` are modified but uncommitted.

## 11. Explicit non-approvals

This record does **not** approve, authorize or imply:

1. that M1 is complete — T04 and every later M1 task remain unapproved;
2. production deployment, or production use of development API keys;
3. any remediation of MEDIUM-2, or any change to T01, T02 or T03;
4. any new environment beyond `sandbox` (T02-Q11 requires separate owner approval);
5. stricter scope rules, revocation or rotation helpers, issuance audit events, CLI commands or HTTP endpoints;
6. any change to F10's accepted scope, or to any other document, contract, schema or migration;
7. any reinterpretation of the decisions it records. Implemented behavior described in §4.2, §5.2 and §6.2 beyond the owner's decisions is evidence only, not a new requirement.

## 12. Unresolved matters and approval

- **MEDIUM-2** (§8.1): requires a separate owner decision and authorization before any T02 change.
- **Production startup refusal** (T02-Q03): required for the future API integration task; not implemented.
- **Scope normalization** (§8.2), **traceback-local secret** (§8.3) and **T03 test gaps** (§8.4): accepted as limitations; any change needs a separate decision.

### Approval

| Field | Value |
|---|---|
| Owner approval of this record | **Approved** |
| Approved by | Project owner |
| Approval date | 2026-12-09 (IST, UTC+05:30) |
| Notes | Creation of this record was approved under ACC-Q1. The owner approved its content and structure on 2026-12-09, with the acceptance dates in §9 corrected as instructed. With that approval it is an SD-1c level 2 record. The approval covers only what this record states: it authorizes nothing in §11, leaves MEDIUM-2 unresolved (§8.1), and does not mean M1 is complete or production-ready. |
