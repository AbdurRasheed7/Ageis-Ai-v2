# Proposed Approval Security Contract

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Contract purpose

This contract completes the approval-security portion of Stage 3 and integrates it with A2/D1 without treating an approval as an execution receipt or a resource barrier. It preserves P0 self-approval prohibition, human-required approval, one eligible human approver for the initial workflow, pending-approval invalidation and one-decision/one-attempt semantics.

## 2. Authenticated decision workflow

The intended interface remains:

`POST /api/v1/approvals/{approval_id}/decision`

The approver is derived from the authenticated principal and credential context. A request-supplied approver ID is ignored or rejected if it differs from the authenticated identity. The workflow accepts decision, reason and expected action fingerprint, then in one control-plane transaction:

1. Loads current approval and action with row versions.
2. Confirms expected states and expiry.
3. Validates authenticated HUMAN principal, tenant, environment and credential binding.
4. Validates assurance, roles, scopes, eligible credential type, authority policy and separation of duties.
5. Validates exact action, fingerprint, subject, resource, operation, policy and registration bindings.
6. Applies approval CAS.
7. Applies the corresponding action transition.
8. Appends approval-decision audit evidence.
9. Commits all changes together.

Audit failure, CAS conflict, stale policy, invalid identity or persistence failure rolls back the approval/action transition. No partially approved record is executable.

## 3. Eligibility predicate

For action tenant T and environment E, the authenticated approver MUST satisfy:

- principal type HUMAN and active;
- principal tenant T and environment E;
- credential belongs to that principal, is active, unexpired, non-revoked, human-interactive and meets required roles/scopes;
- assurance meets the configured minimum according to the owner-approved assurance ordering;
- approver is not the subject, proposer/acting principal or execution worker;
- authority policy is current, valid, scoped to T/E, operation and resource;
- approval binds to the exact action ID, fingerprint, subject, resource, operation, policy and registration snapshots.

The current workspace’s `human_approval_is_eligible()` supplies much of the predicate, but the endpoint/workflow and approval-time evidence are not present. Current execution checks may use current eligible credentials; that cannot prove which credential created the approval.

## 4. Approval evidence

An approved or denied decision must preserve, without secrets:

approval ID; action ID/fingerprint; subject; approver ID/type; tenant/environment; credential ID/version/type; assurance established at decision time; authority policy ID/version/hash; policy and registration snapshot references; resource/operation binding; separation-of-duties result; decision/reason; creation/decision/expiry times; row version; audit event reference.

Credential secrets, reusable tokens and unrestricted resource content are prohibited. Historical approval evidence is a fact and is not erased merely because a credential is later revoked. Current execution eligibility is a separate predicate.

## 5. Invalidation and freshness

Security-relevant changes while approval is PENDING invalidate it and require fresh evaluation under P0. At execution, the Gateway must reject if action, subject, tenant/environment, policy, registration, delegation, resource preconditions, authority policy, expiry, or required human authority is stale.

The owner must decide whether an already APPROVED record transitions to INVALIDATED after approver credential revocation or remains APPROVED but execution-ineligible. This contract does not silently broaden P0’s pending-only invalidation rule.

## 6. State and concurrency

The approval state machine must define the adopted transitions, including whether APPROVED can be invalidated and how PENDING denial changes the action. Two concurrent decisions have one terminal winner. Duplicate decisions return stable existing state or conflict. Approval/action/audit transaction failure leaves no executable partial state. Execution claim must not consume a partially updated approval workflow.

## 7. A2 integration

Approval and its authority policy contribute keys to K(A). An authority-reducing approval/policy change goes through D1 if covered. D1 does not prove human approval; approval evidence does not replace resource barriers. A2’s barrier may block an in-flight approved attempt, subject to the owner-approved scope and participant coverage.

## 8. Required negative tests

Authenticated identity absent; nominated approver substitution; agent/service credential; cross-tenant/environment approver; subject/proposer/worker self-approval; revoked/expired credential; insufficient assurance/role/scope; changed action/fingerprint/resource; stale authority policy; concurrent approve/deny; audit/CAS failure rollback; replayed decision; approval lacking approval-time evidence; approval revocation race at each D1 boundary.
