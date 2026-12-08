# Proposed Authority-Key Registry and Review Gate — Audited Draft

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## 1. Security requirement

The D1 ordering argument is invalid if an execution fence omits a security-relevant fact that a revocation can change. Every fact read by authorization, approval validation, participant selection, or mandatory execution admission must therefore map to a canonical authority key.

An empty, malformed, unsupported, or incomplete key set is not an A2-covered attempt. The Gateway and participant must both fail closed.

## 2. Proposed closed registry

| Fact class | Canonical key | Covered changes |
|---|---|---|
| Acting/subject/approver principal | `principal:<id>` | active state, tenant/environment, type, binding |
| Execution credential | `credential:<id>` | status, expiry, revocation, scopes, roles, assurance, principal binding |
| Approver credential set | `principal_credentials:<id>` | eligible credential insertion/removal/change |
| Delegation | `delegation:<id>` | scope, subject/actor, operation/resource, expiry, status |
| Task | `task:<id>` | active state, expiry, tenant/environment, agent binding |
| Agent registration | `agent_registration:<version>` | status, effective window, content and capability |
| Tool registration | `tool_registration:<version>` | status, effective window, operation, adapter and profile |
| Approval | `approval:<id>` | lifecycle, binding, expiry, invalidation |
| Active policy scope | `policy_scope:<tenant>/<environment>` | activation and security-relevant policy content |
| Approval authority scope | `authority_scope:<tenant>/<environment>` | authority policy content, scope, validity |
| Mutable control-plane precondition | `resource_precondition:<fingerprint>` | only where the control plane can change the precondition |

The registry is proposed, not closed by assertion. The independent key-coverage gate must review every `_validate` read and every future mandatory predicate.

## 3. Canonicalization and isolation

Keys must be ASCII, non-empty, length-bounded, and injectively encoded. Delimiters in IDs must not permit ambiguity or collision. Tenant/environment must be part of scope keys and must be checked against the action context. The package does not assume global ID uniqueness merely because the current SQLite tables use single-column primary keys.

The owner must choose the identifier encoding rule, maximum length, and whether tenant/environment is embedded in every entity key. This is OD-09. Exact tenant/environment matching for approval and cross-scope operations is separately tracked as OD-23.

## 4. Trigger mapping

The coordinator, not the caller, derives K(R) from a whitelisted immutable change specification and current row versions. Every covered authority-reducing repository operation must map to one or more keys before T0. Examples:

- credential revocation → `credential:<id>` and, if approver selection is affected, `principal_credentials:<principal>`;
- delegation revocation → `delegation:<id>`;
- policy activation → exact `policy_scope:<tenant>/<environment>` plus any narrower declared scope;
- registration change → exact registration-version key and affected participant/resource scope;
- approval invalidation → `approval:<id>` and its authority context.

If the affected resource scope cannot be enumerated or matched to a versioned participant registry, the transition cannot be reported A2-committed.

## 5. Participant discovery blocker

The package currently does not establish how a tenant/environment policy change discovers every resource and active fence relying on that policy. A registry of adapters alone is insufficient unless each registered participant declares complete scope and all protected access paths are forced through it. An unregistered resource or direct adapter path can silently bypass the guarantee.

Required owner decision: choose an initial participant model with an explicit finite scope, or approve a narrower A2 claim that excludes non-enumerable resources. This blocks the A2 claim for broad policy/tenant changes.

## 6. GATE-KEYS

Before A2 enablement, independent review must verify:

1. The validation-read inventory equals the registry.
2. Every authority-reducing write has a trigger and K(R) derivation.
3. Every fence stores a non-empty, complete K(A).
4. Every participant checks key-set binding inside its mutation transaction.
5. Unknown keys and malformed encodings fail closed.
6. Cross-tenant and cross-environment isolation is tested.
7. New mandatory predicates invalidate the gate until reviewed.

The gate result is durable, versioned evidence. A failed or stale gate forces `NOT_A2`.

## 7. Registry lifecycle

The participant registry is versioned and immutable for every non-terminal transition. A participant entering `DRAINING` accepts no new claims but remains in existing P(R). Removal cannot shrink P(R). A participant registered after T0 is not silently added to an active transition; a new transition or explicit owner-approved membership rule is required.
