# Proposed Approval Security Contract — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Mandatory security boundary

An approval is evidence of an authorized human decision about one exact action. It is not a resource receipt, execution result, or standalone execution grant. The authenticated approval workflow is required for a complete approval-security claim; current fixtures that directly set `APPROVED` do not establish it.

## 2. Authenticated decision workflow

The proposed endpoint remains:

`POST /api/v1/approvals/{approval_id}/decision`

The approver MUST come from the authenticated principal/credential resolver. A client-supplied approver ID is never authoritative. In one control-plane transaction the workflow must:

1. Load approval/action and expected row versions.
2. Confirm pending/current states and expiry.
3. Validate authenticated HUMAN identity, active status, tenant and environment.
4. Validate human-interactive credential type, current status, expiry, assurance, roles and scopes.
5. Validate authority policy, operation/resource scope and exact action/fingerprint bindings.
6. Apply approval CAS.
7. Apply the corresponding action transition.
8. Append approval audit evidence.
9. Commit all changes together.

Any audit, CAS, identity or persistence failure rolls back the approval/action transition. A partial approval is never executable.

## 3. Required eligibility predicate

For action context `(tenant=T, environment=E)`, the authenticated approver must be:

- an active HUMAN principal in T/E;
- distinct from subject, proposer/acting principal and execution worker;
- bound to an active, unexpired HUMAN_INTERACTIVE credential;
- within the authority policy’s eligible principal/credential types;
- at or above the owner-approved assurance requirement;
- within required roles/scopes;
- approving the exact action, fingerprint, subject, resource, operation, policy and registration context.

The current source’s `human_approval_is_eligible()` covers several predicates, but Teammate 2 correctly identifies the missing authenticated submission workflow and incomplete approval-time evidence. The current Gateway must not search for an arbitrary currently eligible credential and represent that as proof of the credential used at approval time.

## 4. Approval-time evidence

The durable approval decision must record, without secrets: approval/action/fingerprint; subject; approver ID/type; tenant/environment; credential reference, version and type; assurance established at decision time; authority policy ID/version/hash; policy/registration snapshots; resource/operation binding; separation-of-duties result; decision/reason; creation/decision/expiry times; row version; and audit reference.

Historical approval evidence is preserved as fact. Later credential revocation must not erase it. Whether an already-approved record transitions to `INVALIDATED`, or remains historical `APPROVED` but fails current execution eligibility, is an owner decision. P0 explicitly names pending approvals; the contract must not silently broaden that rule.

## 5. Freshness and invalidation

Pending approvals are invalidated by P0 security-relevant changes: policy, permission, registration, credential authority, delegation, approval authority or resource preconditions. Execution independently revalidates action/fingerprint, subject, acting identity, tenant/environment, delegation, policy, registration, resource preconditions, authority policy, expiry, approval state and current human eligibility.

Approval credential revocation after approval is a required negative test and an explicit owner decision for lifecycle semantics. It blocks a complete approval-security claim until decided and tested.

## 6. State and concurrency requirements

The adopted state machine must define PENDING→APPROVED/DENIED/EXPIRED/CANCELLED/INVALIDATED, corresponding action transitions, and whether APPROVED can later be invalidated. Two concurrent decisions have one terminal winner. Duplicate decisions return stable state or conflict. Approval/action/audit transaction failure leaves no executable partial state.

## 7. A2 relationship

Approval, approver principal/credential context and authority policy contribute to K(A). A covered authority change may barrier an in-flight approved execution, but D1 does not prove that a human approved the action. A resource receipt proves only resource-side operation evidence; it must never be interpreted as human approval.

## 8. Blocking gaps

The current workspace has no authenticated approval-decision use case or endpoint, no complete approval-time evidence model, and unresolved assurance ordering. These gaps do not invalidate the D1 ordering protocol, but they block any claim that the initial A2 package includes complete approval security.

## 9. Initial A2 boundary

Approval-required operations are explicitly outside the initial A2 claim. This is a claim boundary, not an approval bypass: P0 approval requirements remain mandatory, and an approval-required operation is rejected or deferred when this proposed authenticated workflow and evidence contract is not available. OD-10–OD-14 and OD-23 remain future approval-scope decisions in the canonical register.
