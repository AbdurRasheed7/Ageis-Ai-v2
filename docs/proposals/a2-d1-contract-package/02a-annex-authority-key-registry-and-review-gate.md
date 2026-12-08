# Annex 02a — Authority-Key Registry and Review Gate

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Purpose

The D1 proof is valid only when every security-relevant fact used by execution validation is represented in the attempt’s authority-key set. This annex defines the proposed closed registry, normalization rules and readiness gate. The registry is a contract artifact; the current implementation has no A2 registry.

## 2. Canonical key registry

| Class | Canonical form | Source fact | Proposed change trigger |
|---|---|---|---|
| Principal | `principal:<principal_id>` | acting, subject, approver principal | activation/deactivation, tenant/environment/type change |
| Credential | `credential:<credential_id>` | execution credential | status, expiry, scopes, roles, assurance, principal binding |
| Principal credentials | `principal_credentials:<principal_id>` | dynamic approver credential selection | add/remove/modify eligible credential |
| Delegation | `delegation:<grant_id>` | delegated execution | grant scope, expiry, status, subject/actor binding |
| Task | `task:<task_id>` | task state, expiry, tenant/environment | state, expiry, scope or binding change |
| Agent registration | `agent_registration:<version_id>` | agent binding | status/content/effective-window change |
| Tool registration | `tool_registration:<version_id>` | operation, adapter and security profile | status/content/effective-window change |
| Approval | `approval:<approval_id>` | exact approval record | lifecycle or evidence invalidation |
| Policy scope | `policy_scope:<tenant>/<environment>` | active policy snapshot | policy activation or security-relevant policy content |
| Authority scope | `authority_scope:<tenant>/<environment>` | current approval authority | authority policy activation/content/scope |
| Resource precondition | `resource_precondition:<fingerprint>` | resource-version/precondition context | only if a mutable control-plane fact changes it |

Keys are ASCII, non-empty, length-bounded, canonicalized, and compared as exact strings. Tenant/environment are included in scope keys and must be bound to the action context. IDs must not contain delimiters that make key parsing ambiguous; the final character policy is OD-09. Exact scope matching for approval and cross-scope operations is OD-23.

## 3. Coverage rules

The Gateway must produce K(A) after reading the complete current authorization context and before fence registration. Each fact read by `_validate`, approval validation, participant resolution or any future mandatory predicate must map to a key. A dynamic list read, such as approver credentials, maps to the principal-credentials key rather than silently producing an unkeyed snapshot.

Action and decision rows are excluded only as single-use execution-control records; this exclusion must be re-approved if either row becomes an independently mutable authority source. A missing, empty, unknown or malformed key set fails closed and yields `NOT_A2`.

## 4. Change-trigger mapping

Every coordinator-supported authority-reducing write must declare its K(R) before T0. A write may not rely on the caller to supply the key set. The coordinator derives or validates it from the immutable change specification and current row versions. If the affected resource scope cannot be enumerated or matched to the participant registry, the request remains non-A2/pending and cannot be reported committed.

## 5. Tenant and environment isolation

Principal IDs and other IDs are not assumed globally unique merely because the current SQLite schema uses single-column primary keys. The implementation proposal must either preserve globally unique IDs or include tenant/environment in every key and uniqueness constraint. Cross-tenant authority changes must not install barriers for another tenant. Cross-tenant approvers are rejected by the approval contract.

## 6. GATE-KEYS

Before enabling A2 ENFORCE or reporting an A2 claim, an independent review must verify:

1. The validation-read inventory matches the registry.
2. Every authority-changing repository operation maps to a trigger and K(R).
3. Every participant checks key-set binding inside its mutation transaction.
4. Unknown and unsupported keys fail closed.
5. Key length/canonicalization is tested at T0 and participant boundaries.
6. Tenant/environment isolation has cross-tenant regression and negative tests.
7. Any new mandatory predicate reruns this gate.

The gate result is versioned and immutable evidence. A failed or stale gate forces claim level `NOT_A2`.

## 7. Participant-readiness gate

In addition to GATE-KEYS:

- Participant registry is versioned and immutable for active intents.
- No active fence has an empty key set before A2 enablement.
- Legacy outbox and historical attempt records are classified.
- Coordinator resolver is running and restartable.
- Resource barrier/receipt durability and authentication attestations exist.
- Control-plane and participant durability profiles are recorded.
- No mixed-version process can report A2.
