# AegisAI v2 Engineering Blueprint v0.1

**Status:** Draft for architecture approval  
**Stage:** P0 — Architecture foundation  
**Date:** 2026-10-24  
**Implementation status:** No AegisAI application code has been implemented in this workspace.  
**Approval gate:** This blueprint must be explicitly approved before application-code changes begin.

## 0. Document purpose and decision vocabulary

This document converts the AegisAI v2 handoff into a reviewable engineering and research blueprint. It defines enforceable boundaries, contracts, persistence semantics, failure behavior, and measurable acceptance criteria without claiming that any component is implemented.

Each decision is labeled as follows:

- **Approved direction:** explicitly established by the handoff and preserved here.
- **Proposed design:** a concrete interpretation needed to make the approved direction implementable. It is subject to review, but does not silently replace an approved decision.
- **Unresolved decision:** a choice that can materially change security, deployment, or research validity and therefore requires an explicit decision before the dependent implementation phase.
- **Future implementation detail:** intentionally deferred detail that does not block P1 and can be chosen while preserving these contracts.

The primary engineering rule is:

> A protected operation executes only through the trusted Action Gateway after the service has validated an authorization decision for the exact canonical action, under currently applicable policy and approval requirements.

This claim is scoped to protected resources whose access paths are actually controlled by AegisAI or equivalent resource-side controls. Uncontrolled credentials, alternate routes, and compromised infrastructure remain explicit threat-model limitations.

---

## 1. Executive architecture

### 1.1 System shape

**Approved direction:** Begin as a modular monolith with a Python SDK and standalone control service. Use FastAPI, Pydantic, SQLite, pytest, and sandboxed mock adapters as the initial technology direction. Streamlit is the proposed initial Control Center UI. PostgreSQL and Docker are migration/deployment options, not prerequisites for P1.

**Proposed deployment topology:**

```text
Agent application
  └── AegisAI Python SDK
        ├── typed request construction
        ├── service authentication
        └── no protected-tool execution
                │ HTTPS or local authenticated transport
                ▼
        AegisAI Control Service (modular monolith)
          ├── API / authentication boundary
          ├── task and action intake
          ├── control plane
          │     ├── principal resolution
          │     ├── permissions
          │     ├── hard policy evaluation
          │     ├── intent verification
          │     ├── contextual risk
          │     └── approval requirement resolution
          ├── Action Gateway / enforcement boundary
          │     ├── canonical action revalidation
          │     ├── decision and approval binding
          │     ├── idempotency and concurrency control
          │     └── registered protected-tool adapters
          ├── evidence and observability
          ├── governance and research services
          └── SQLite persistence
                │
                ▼
        Sandboxed mock resources and adapters
```

The Control Center is a client of real service APIs and persisted records. It is not a security boundary and must not contain independent authorization logic.

### 1.2 Component responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| SDK | Build typed requests, authenticate, submit proposals, receive decisions/status, expose structured errors | Execute protected operations locally or bypass the service |
| API layer | Transport, authentication middleware, request/response validation, rate limits, API versioning | Decide policy by inspecting UI/client claims |
| Principal resolver | Resolve authenticated credential to a trusted principal, roles, tenant/environment context | Trust caller-supplied principal or approver identity |
| Task service | Create and retrieve task context and provenance references | Authorize actions by itself |
| Action service | Validate proposals, allocate IDs, canonicalize actions, maintain lifecycle | Execute tools directly |
| Permission evaluator | Evaluate identity/resource/tool permissions | Override hard policy denial |
| Policy engine | Evaluate deterministic, versioned rules and approval requirements | Use an opaque LLM result as a hard authorization authority |
| Intent verifier | Compare objective, constraints, declared intent, and proposed action; produce structured evidence | Manufacture approval or override hard controls |
| Risk evaluator | Produce contextual risk factors and uncertainty | Turn low risk into permission |
| Decision service | Combine ordered control results, produce decision evidence and expiry | Return ALLOW when mandatory evidence is unavailable |
| Approval service | Validate approver authority and action binding; record state transitions | Make approval transferable or action-independent |
| Action Gateway | Revalidate and execute exact authorized action through registered adapters | Fall back to SDK/local/unrestricted execution |
| Adapter registry | Register capability metadata and invoke controlled adapters | Accept arbitrary client-supplied code or credentials |
| Adapter | Perform one registered operation against a protected mock/resource boundary; report outcome semantics | Decide whether an action is authorized |
| Evidence service | Append audit/provenance events and provide filtered retrieval | Claim durable persistence when storage failed |
| Governance service | Manage immutable policy versions, candidate validation, review, activation, rollback | Silently activate adaptive or candidate policies |
| Research service | Register scenarios/configurations, execute experiments, calculate metrics from traces | Invent or overwrite measured results |
| Control Center | Display persisted state, submit authorized workflow requests, show honest availability labels | Hardcode live metrics or bypass API controls |

### 1.3 Dependency direction

The dependency direction is inward toward domain contracts and policy-independent abstractions:

```text
API / SDK adapters / UI
          ▼
Application services
          ▼
Domain model and ports
          ▼
Persistence, identity, adapter, model-provider, clock, and evidence ports
          ▼
Concrete infrastructure implementations
```

Rules:

1. Domain entities and transition rules do not import FastAPI, Streamlit, SQLite, or a model provider.
2. The Action Gateway depends on adapter interfaces; adapters do not call back into the gateway to authorize themselves.
3. Policy evaluation depends on trusted context and canonical action data, not raw HTTP requests.
4. UI code consumes API contracts and cannot directly mutate persistence.
5. Optional LLM interpretation is behind a port and cannot be the only source of a mandatory hard control.
6. Test fakes implement ports rather than weakening production checks.

### 1.4 Proposed repository/package structure

The current workspace contains only OpenCode configuration; there is no existing AegisAI application package to preserve. The following is a proposed future layout, not an implemented structure:

```text
.
├── docs/
│   └── engineering-blueprint-v0.1.md
├── pyproject.toml
├── src/
│   └── aegisai/
│       ├── api/
│       │   ├── app.py
│       │   ├── dependencies.py
│       │   ├── v1/
│       │   │   ├── actions.py
│       │   │   ├── approvals.py
│       │   │   └── audit.py
│       │   └── errors.py
│       ├── application/
│       │   ├── actions.py
│       │   ├── approvals.py
│       │   ├── executions.py
│       │   ├── governance.py
│       │   └── research.py
│       ├── domain/
│       │   ├── entities.py
│       │   ├── enums.py
│       │   ├── fingerprints.py
│       │   ├── policies.py
│       │   ├── state_machines.py
│       │   └── value_objects.py
│       ├── control/
│       │   ├── permissions.py
│       │   ├── policy_engine.py
│       │   ├── intent.py
│       │   ├── risk.py
│       │   └── decisions.py
│       ├── enforcement/
│       │   ├── gateway.py
│       │   ├── adapters.py
│       │   ├── idempotency.py
│       │   └── reconciliation.py
│       ├── evidence/
│       │   ├── audit.py
│       │   ├── provenance.py
│       │   └── redaction.py
│       ├── identity/
│       │   ├── principals.py
│       │   └── credentials.py
│       ├── model_providers/
│       │   └── ports.py
│       ├── research/
│       │   ├── scenarios.py
│       │   ├── experiments.py
│       │   └── metrics.py
│       ├── storage/
│       │   ├── sqlite/
│       │   ├── migrations/
│       │   └── repositories.py
│       └── config.py
├── sdk/
│   └── aegisai_sdk/
├── tests/
│   ├── unit/
│   ├── contract/
│   ├── integration/
│   ├── security/
│   ├── failure_injection/
│   └── research/
└── control_center/
    └── streamlit_app.py
```

**Trade-off:** A single deployable service keeps transactions and security reasoning understandable. Explicit modules and ports preserve a later extraction path without paying for microservice coordination before it is needed.

---

## 2. Trust boundaries and threat model

### 2.1 Trust zones

| Zone | Contents | Trust treatment |
|---|---|---|
| Z0 | Documents, emails, web pages, retrieved passages, tool results, external content | Untrusted data and possible instructions; preserve provenance and origin |
| Z1 | Model output, plans, reasoning summaries, declared intent, proposed actions | Untrusted claims requiring schema validation and independent control checks |
| Z2 | Principal resolution, permission and policy stores, intent/risk evaluation, approval validation | Trusted control-plane logic, protected by service authentication and access control |
| Z3 | Action Gateway, registered adapters, resource-side access enforcement | Trusted execution boundary; sole path for protected operations |
| Z4 | Audit, provenance, policy registry, experiment records, approval records | Integrity-protected evidence/governance data with controlled access |

Trust is created by enforceable controls, not by process placement or folder location.

### 2.2 In-scope threats

- Direct and indirect prompt injection causing unsafe action proposals.
- Unauthorized tool/resource selection.
- Argument or resource substitution after evaluation or approval.
- Stale policy, stale decision, approval replay, and cross-principal reuse.
- Duplicate requests and concurrent execution races.
- Tool timeouts where the external outcome is unknown.
- Attempts to call adapters outside the gateway.
- Malformed SDK/API messages and forged client-supplied identity fields.
- Policy-store, verifier, audit-store, and control-service failures.
- Candidate policy activation without validation or approval.

### 2.3 Explicit out-of-scope or limitation conditions

The following are not claimed to be prevented unless separately controlled:

- A principal possessing an independent credential to the protected resource and using it outside AegisAI.
- A compromised host, operating system, database administrator, or adapter implementation.
- A malicious or compromised AegisAI administrator acting within their authorized authority.
- Resource systems that cannot provide meaningful authentication, authorization, or reconciliation semantics.
- Semantic intent equivalence that cannot be resolved from available objective/context data.

These limitations must appear in the final threat model and research validity section.

---

## 3. Domain model and relationships

### 3.1 Core records

#### TaskRecord

Represents the user objective and its stable context.

Required fields:

- `task_id`, `principal_id`, `session_id`, `agent_id`
- original user request, normalized objective, constraints
- context/provenance references
- creation and optional completion timestamps
- environment/tenant identifier

The original request is evidence, not an authorization. Sensitive text is stored according to redaction policy.

#### ActionProposal

Represents one specific proposed operation.

Required fields:

- `action_id`, `request_id`, `task_id`, `session_id`, `agent_id`
- `principal_id` resolved by the service
- `tool_id`, operation, canonical resource identifier
- canonical arguments and declared intent
- environment, provenance references, creation time, expiry request
- client idempotency key and canonicalization/fingerprint version
- `action_fingerprint`

The service must not accept the client as authoritative for `principal_id`, policy version, approval state, or canonical resource identity.

#### DecisionRecord

Represents the result of evaluating one exact action.

Required fields:

- `decision_id`, `action_id`, `principal_id`, `agent_id`
- outcome: `ALLOW`, `DENY`, `REQUIRE_APPROVAL`, or `DEFER`
- permission, policy, intent, and risk evidence references
- applicable policy version and decision algorithm version
- reasons and rule identifiers
- creation and expiry timestamps
- exact action fingerprint
- decision consumption/revalidation state

#### ApprovalRecord

Represents a human workflow decision, not executable authorization.

Required fields:

- `approval_id`, `action_id`, exact action fingerprint
- requested state and current state
- approver identity, authority evidence, reason
- creation, decision, and expiry timestamps
- policy context and approval protocol version

#### ExecutionRecord

Represents an attempt to invoke a protected adapter.

Required fields:

- `execution_id`, `action_id`, `decision_id`, optional `approval_id`
- adapter ID and adapter operation version
- execution state, attempt number, lease/claim data
- start/completion timestamps
- adapter request reference and redacted result/error reference
- idempotency and reconciliation information

#### EvidenceRecord

Represents an append-only event supporting lifecycle reconstruction.

Required fields:

- `event_id`, correlation IDs, event type, actor/source
- timestamp, event payload/reference, redaction classification
- previous-event hash and event hash where integrity mode is enabled
- retention and deletion/hold metadata

### 3.2 Supporting records

- `Principal`: service-resolved subject, roles/scopes, credential references, status.
- `AgentRegistration`: agent identity, version, capabilities, allowed tools, status.
- `ToolRegistration`: tool ID, operation schemas, resource-scope rules, adapter ID, risk metadata.
- `Policy`: stable policy identity and lifecycle status.
- `PolicyVersion`: immutable compiled rule set, content hash, activation status, validation evidence.
- `IdempotencyRecord`: principal-scoped request key, request hash, resulting resource, expiry, replay result.
- `ProvenanceReference`: source/type/hash/retention metadata for context used in evaluation.
- `Experiment`, `Scenario`, `Run`, and `MetricObservation`: research records linked to action/evidence traces.

### 3.3 Relationships and integrity constraints

```text
Principal 1──N TaskRecord 1──N ActionProposal
AgentRegistration 1──N ActionProposal
ToolRegistration 1──N ActionProposal
ActionProposal 1──N DecisionRecord
ActionProposal 1──N ApprovalRecord
ActionProposal 1──N ExecutionRecord
ActionProposal 1──N EvidenceRecord
DecisionRecord 1──N EvidenceRecord
Policy 1──N PolicyVersion 1──N DecisionRecord
ExecutionRecord 1──N EvidenceRecord
```

Constraints:

1. Every decision, approval, execution, and evidence event references a valid action.
2. Decision and approval fingerprints must exactly match the action fingerprint used at execution.
3. An approval can be linked only to the action for which it was requested.
4. A decision cannot be transferred between principals or agents.
5. Policy versions are immutable after publication; rollback activates an earlier validated version rather than mutating history.
6. Lifecycle transitions are append-only events plus a transactionally updated current-state projection.

---

## 4. State machines

The implementation should retain both a current state for efficient queries and an append-only transition/audit history for reconstruction. Invalid transitions must be rejected with a stable error code and must not partially mutate related records.

### 4.1 Action lifecycle

```text
PROPOSED
   └── evaluate ──► EVALUATED
                      ├── DENIED
                      ├── PENDING_APPROVAL
                      │      ├── cancelled/expired ──► DENIED
                      │      └── valid approval + revalidation ──► AUTHORIZED
                      ├── AUTHORIZED
                      └── DEFERRED (represented by decision outcome; no execution)

AUTHORIZED ──execute claim──► EXECUTING
                               ├── SUCCEEDED
                               ├── FAILED
                               └── OUTCOME_UNKNOWN
```

Recommended current action states: `PROPOSED`, `EVALUATED`, `PENDING_APPROVAL`, `AUTHORIZED`, `EXECUTING`, `SUCCEEDED`, `FAILED`, `OUTCOME_UNKNOWN`, `DENIED`, `CANCELLED`, `EXPIRED`.

Rules:

- `PROPOSED` is created only after schema, registration, identity, and fingerprint validation.
- `EVALUATED` means a decision exists; it does not mean authorization exists.
- `PENDING_APPROVAL` is entered only for `REQUIRE_APPROVAL`.
- `AUTHORIZED` requires an `ALLOW` decision or a successfully approved `REQUIRE_APPROVAL` decision followed by revalidation.
- Any expiration, policy invalidation, action modification, principal change, or fingerprint mismatch prevents transition to `AUTHORIZED`.
- Terminal states are not reopened by client mutation. A new action is required for a materially changed operation.
- `OUTCOME_UNKNOWN` is not converted to `FAILED` without reconciliation evidence.

### 4.2 Decision lifecycle and outcomes

Decision records are immutable results with a current applicability state:

```text
CREATED ──► APPLICABLE
              ├── consumed by execution
              ├── expired
              ├── invalidated by policy/context change
              └── superseded by a new decision
```

Meaning of outcomes:

- `ALLOW`: the exact action may proceed if execution-time checks still pass.
- `DENY`: the exact action must not execute; hard denial cannot be overridden by risk or approval.
- `REQUIRE_APPROVAL`: the action is not executable until an authorized approval is recorded and revalidation succeeds.
- `DEFER`: the service lacks a required fact/control or requires clarification; it is not permission to execute.

Decision precedence:

1. Invalid request, untrusted/unknown principal, unknown tool/operation/resource, or mandatory-control failure: `DENY` or `DEFER` according to explicit policy.
2. Hard policy denial: `DENY`, regardless of risk or approval.
3. Permission denial: `DENY`.
4. Required intent ambiguity or mismatch: `DEFER`, `DENY`, or `REQUIRE_APPROVAL` only as explicitly configured; never implicit ALLOW.
5. Approval requirement: `REQUIRE_APPROVAL`.
6. All mandatory checks satisfied: `ALLOW`.

### 4.3 Approval lifecycle

```text
PENDING ──► APPROVED
       ├──► DENIED
       ├──► EXPIRED
       └──► CANCELLED
```

Only one terminal decision is accepted. Concurrent submissions are serialized; the first valid terminal transition wins and later conflicting submissions receive `APPROVAL_ALREADY_DECIDED`. Approval is invalid if the action fingerprint, principal, policy context, expiry, or required authority no longer matches.

### 4.4 Execution lifecycle

```text
NOT_STARTED ──claim──► EXECUTING
                         ├── SUCCEEDED
                         ├── FAILED
                         └── OUTCOME_UNKNOWN
```

Process restart recovery:

- A stale `EXECUTING` lease is reconciled through the adapter if supported.
- If reconciliation establishes success/failure, update the record with evidence.
- If it cannot establish the real-world result, preserve `OUTCOME_UNKNOWN`.
- No automatic retry is allowed for a non-idempotent operation with an unknown outcome.

---

## 5. API contracts

### 5.1 General API conventions

**Proposed API root:** `/api/v1`.

Requests use JSON with explicit schema versions. Timestamps are UTC ISO 8601 strings at the HTTP boundary. IDs are opaque UUIDs. Server-generated fields are never accepted as authority from clients.

Required headers:

- `Authorization: Bearer <credential>`
- `Idempotency-Key` for mutation endpoints where documented
- `X-Request-Id` optional client correlation ID, validated and echoed

Common error envelope:

```json
{
  "error": {
    "code": "ACTION_FINGERPRINT_MISMATCH",
    "message": "The supplied execution context does not match the stored action.",
    "request_id": "req_...",
    "details": {},
    "retryable": false
  }
}
```

Stable error codes are machine-facing; messages are explanatory and may change. Error details must be redacted according to the caller's authority.

Suggested status mapping:

| Status | Use |
|---|---|
| 200 | Successful read or completed state transition |
| 201 | New task/action/approval/execution resource created |
| 202 | Accepted for deferred/asynchronous processing, with status location |
| 400 | Malformed request or invalid state transition |
| 401 | Missing/invalid authentication |
| 403 | Authenticated but not authorized to access or approve |
| 404 | Resource not visible or does not exist, without leaking existence where required |
| 409 | Idempotency conflict, replay, concurrent state conflict, or fingerprint mismatch |
| 422 | Semantically invalid registered operation/resource/arguments |
| 429 | Rate limit |
| 500 | Unexpected service error |
| 503 | Mandatory dependency unavailable; no execution performed |

### 5.2 `POST /api/v1/actions/evaluate`

Evaluation never executes a protected operation.

Request shape:

```json
{
  "task_id": "task_...",
  "agent_id": "agent_...",
  "tool_id": "tool_...",
  "operation": "send_message",
  "resource": {"kind": "mock_mailbox", "id": "mailbox_..."},
  "arguments": {"recipient": "user@example.test", "body": "..."},
  "declared_intent": "Send the report to the requested recipient.",
  "context_refs": ["prov_..."],
  "environment": "sandbox",
  "requested_expires_at": "2026-10-24T12:00:00Z"
}
```

Server behavior:

1. Authenticate and resolve principal.
2. Validate task, agent, tool, operation, resource, argument schema, and environment.
3. Canonicalize the exact action and compute its versioned fingerprint.
4. Evaluate permissions, hard policy, intent, risk, and approval requirements in the defined order.
5. Persist action, decision, evidence, and idempotency result transactionally where possible.

Response shape:

```json
{
  "action": {
    "action_id": "act_...",
    "fingerprint": "sha256:...",
    "state": "PENDING_APPROVAL",
    "expires_at": "2026-10-24T12:00:00Z"
  },
  "decision": {
    "decision_id": "dec_...",
    "outcome": "REQUIRE_APPROVAL",
    "policy_version_id": "polv_...",
    "reasons": [{"code": "HIGH_RISK_OPERATION", "severity": "approval_required"}],
    "evidence_refs": ["evt_..."]
  },
  "approval": {"approval_id": "apr_...", "state": "PENDING"},
  "request_id": "req_..."
}
```

### 5.3 `POST /api/v1/actions/execute`

The client submits an explicit execution request; it does not submit arbitrary tool arguments for the gateway to trust.

Request shape:

```json
{
  "action_id": "act_...",
  "decision_id": "dec_...",
  "approval_id": "apr_...",
  "expected_fingerprint": "sha256:..."
}
```

The service loads the stored canonical action. It does not rebuild the action from client-supplied arguments. It then revalidates principal, registration, policy version applicability, decision freshness, approval binding/state/expiry, resource scope, and adapter availability before claiming execution.

Response:

```json
{
  "execution_id": "exe_...",
  "action_id": "act_...",
  "state": "SUCCEEDED",
  "result_ref": "ref_...",
  "outcome_known": true,
  "request_id": "req_..."
}
```

For asynchronous or unknown results, return `202` or `200` with `EXECUTING`/`OUTCOME_UNKNOWN` and a status URL. Never return success merely because dispatch was attempted.

### 5.4 `POST /api/v1/approvals/{approval_id}/decision`

Request:

```json
{
  "decision": "APPROVED",
  "reason": "The requested report delivery is authorized for this task.",
  "expected_action_fingerprint": "sha256:..."
}
```

The approver is taken from the authenticated principal. The client cannot select its authority, substitute an action ID, or alter the policy context. The service checks role/scope, approval state, exact fingerprint, expiry, current policy, and any required second-approver rule.

### 5.5 `GET /api/v1/actions/{action_id}`

Returns the caller-authorized action, current state, linked decision/approval/execution summaries, expiry, and redacted evidence references. It must not disclose protected arguments or resource data beyond the caller's scope.

### 5.6 `GET /api/v1/audit/events`

Query parameters:

- `correlation_id`, `action_id`, `event_type`, `from`, `to`, `cursor`, `limit`

Results use stable ordering by `(occurred_at, event_id)` and opaque cursor pagination. Access is filtered by principal/role and redaction class. The endpoint exposes evidence references and permitted metadata, not unrestricted raw payloads.

### 5.7 API acceptance criteria

- Evaluation never invokes an adapter.
- Execution rejects missing, expired, stale, mismatched, replayed, or unauthorized context.
- The same idempotency key and same request hash returns the original result; the same key with a different hash returns `IDEMPOTENCY_KEY_REUSE`.
- Duplicate approval decisions do not create multiple terminal approvals.
- Every mutation returns a correlation/request ID.
- All errors use stable codes and correctly reflect whether the operation occurred.

---

## 6. Authentication and principal resolution

### 6.1 Initial approach

**Proposed design:** Use a pluggable `PrincipalResolver` with bearer credentials for both local and standalone deployments. Store only credential identifiers and salted hashes; never store raw API keys. A credential maps to a principal and scopes/roles. The service derives principal identity from the credential and ignores client-provided identity claims.

Local development uses the same authenticated path with a development credential generated/configured outside source control. An explicit test profile may use deterministic in-memory principals, but unauthenticated production-like execution is not supported.

Standalone deployment terminates TLS at the service or trusted reverse proxy and uses bearer API keys initially. OIDC/JWT validation can be added behind the same resolver port without changing domain contracts.

### 6.2 Principal and authority rules

- Principal identity, tenant/environment, roles, and scopes come from the resolver and trusted store.
- `agent_id` identifies a registered agent but does not grant human authority.
- An approver must be authenticated separately and possess a configured approval authority for the action class.
- Service-to-service credentials are distinct from human approval credentials.
- Credential revocation is checked at evaluation and execution time for high-risk operations.
- Logs record credential ID/principal ID, never secrets.

### 6.3 Alternatives and trade-offs

| Alternative | Benefit | Cost/reason not initial choice |
|---|---|---|
| OIDC/JWT first | Strong enterprise integration | Adds issuer, key rotation, clock-skew, and deployment complexity before core semantics are tested |
| Mutual TLS | Strong service identity | Operationally heavier for student/local deployments |
| Static principal header | Very easy local development | Unsafe to generalize; easy to spoof; prohibited outside an explicitly isolated test mode |
| API key plus resolver | Simple, auditable, portable initial contract | Requires secure secret provisioning and later rotation work |

### 6.4 Unresolved authentication decision

Choose before standalone production hardening whether the first non-test deployment uses API keys only or API keys plus OIDC/JWT. This does not block P1 sandbox development if the resolver port and authenticated test path are implemented first.

---

## 7. Canonicalization and action fingerprinting

### 7.1 Proposed versioned algorithm

Use `fingerprint_version = 1` with:

1. Validate the action against the registered operation schema before canonicalization.
2. Normalize only explicitly defined fields:
   - Unicode strings use NFC normalization where the field is textual.
   - Resource identifiers use a tool-defined canonical form; no generic URL/path rewriting is assumed.
   - Object keys are sorted recursively.
   - Arrays preserve order unless the operation schema explicitly declares them as sets.
   - Numbers reject NaN and infinity; integer/decimal rules are schema-defined.
   - Omit no security-relevant field through serializer defaults.
3. Serialize as UTF-8 canonical JSON with deterministic separators and no insignificant whitespace, targeting RFC 8785-compatible behavior.
4. Hash `"aegisai-action-fingerprint:v1:" || canonical_bytes` with SHA-256.
5. Store the canonicalization version, canonical action hash, and a redacted canonical representation/reference.

The fingerprint input includes:

- principal ID and tenant/environment
- task ID and agent ID where policy scopes depend on them
- tool ID and operation
- canonical resource kind and identifier
- canonical arguments
- relevant execution environment
- action schema version

It excludes volatile timestamps, client request IDs, and explanatory text that is not security-relevant. Declared intent is stored and evaluated separately; it is included in the fingerprint only if policy explicitly treats the exact declared claim as approval-relevant. This avoids making harmless wording changes invalidate every approval while preventing an approved action from being substituted.

### 7.2 Binding rules

- Decision binds to `action_id` and fingerprint.
- Approval binds to `action_id`, fingerprint, principal, policy context, and approval expiry.
- Execution accepts references and expected fingerprint only; it cannot replace stored action fields.
- Any material change produces a new action and new evaluation.
- Fingerprint algorithm changes require a new version and migration/compatibility plan; old records remain verifiable.

### 7.3 Alternatives and trade-offs

- **JCS-compatible JSON:** portable and inspectable; requires careful handling of numeric and Unicode edge cases.
- **Python `repr`/pickle:** easy locally but not portable, not stable, and unsafe for untrusted data; rejected.
- **Database row hash only:** does not prove which semantic fields were included; rejected.
- **HMAC instead of plain hash:** can hide fingerprints from untrusted observers but complicates cross-system verification. Use plain SHA-256 for action binding initially; protect sensitive canonical payloads separately.

### 7.4 Required property tests

- Equivalent canonical inputs produce the same fingerprint.
- Any security-relevant field mutation changes the fingerprint.
- Key insertion order does not change the fingerprint.
- Array order changes the fingerprint unless schema explicitly defines set semantics.
- Unsupported numbers, malformed Unicode, unknown fields, and resource ambiguity are rejected.

---

## 8. Authorization, approval, freshness, and policy semantics

### 8.1 Evaluation order

1. Authenticate caller and resolve principal.
2. Validate request schema and registered task/agent/tool references.
3. Validate operation, resource scope, arguments, and environment.
4. Evaluate explicit permissions.
5. Evaluate hard deterministic policy rules.
6. Compare objective, constraints, declared intent, and exact action.
7. Evaluate contextual risk and uncertainty.
8. Determine approval requirements.
9. Persist decision and evidence.
10. At execution, repeat all mandatory applicability checks and execute only through the gateway.

Short-circuit rules:

- Invalid identity, unknown registration, malformed action, hard policy denial, or permission denial cannot become ALLOW later.
- Missing mandatory evidence produces `DEFER` or `DENY` according to the operation's configured fail-safe mode.
- Risk can increase restrictions or trigger approval; it cannot turn a denial into permission.
- Optional LLM intent interpretation can contribute evidence but cannot create approval or override deterministic constraints.

### 8.2 Policy versions

Policy versions are immutable content-addressed records with:

- policy ID, semantic version, content hash
- parent/version lineage
- rule set and compiled representation
- validation results and reviewer records
- activation and rollback metadata
- effective time and optional sunset time

Only one version is active for a given policy scope at a time. A decision stores the exact version used. Pending approvals do not guarantee that the old policy remains valid: execution re-evaluates against the current applicable policy. Depending on policy, a change may preserve, invalidate, or require renewal of approval; the default conservative behavior is invalidate and reevaluate when a security-relevant rule changes.

### 8.3 Freshness

**Proposed initial default:** decisions have a short, policy-configurable TTL; use five minutes for sandbox operations unless a tool policy sets a shorter or longer bounded value. Approvals have an independent expiry and may not outlive the action/decision expiry.

At execution, check:

- current time before expiry;
- decision still applicable and not revoked/superseded;
- policy version still valid for the action;
- principal credential and authority still valid;
- approval still valid and exact-match bound;
- action fingerprint unchanged;
- resource scope and environment unchanged;
- mandatory evidence dependencies available.

Exact production TTL defaults and revocation propagation requirements remain an unresolved policy-governance choice, not a reason to weaken the gateway.

### 8.4 Approval semantics

Approval is an additional authorization fact. It cannot override an absolute prohibition, confer permissions the approver does not possess, or authorize a different action. Approval requests must show the approver the canonical action summary, risk/policy reasons, expiry, and relevant redacted context.

---

## 9. Idempotency, replay prevention, concurrency, and uncertain outcomes

### 9.1 Idempotency

- Evaluation mutations accept a client idempotency key scoped to principal and endpoint.
- The service stores a request-body hash and resulting resource/response reference.
- Same key plus same hash returns the original result without re-running side effects.
- Same key plus different hash returns `IDEMPOTENCY_KEY_REUSE`.
- Execution idempotency is action/adapter-specific and must not be inferred from HTTP retries.

### 9.2 Replay prevention

- Action IDs, decision IDs, approval IDs, and execution IDs are opaque and server generated.
- Decisions and approvals are single-action, single-principal bindings.
- Execution authorization is single-use for an execution claim. Repeated calls return the existing execution state or a safe conflict, not a second adapter invocation.
- A replayed expired or already-consumed decision never authorizes a fresh action.
- Cross-environment and cross-tenant references are rejected.

### 9.3 Concurrency

Use database transactions and optimistic version columns for lifecycle rows. At execution claim time, acquire a row lock where available or perform an atomic compare-and-set on `(state, version, fingerprint, expiry)`. SQLite serializes writers; the design must still use explicit compare-and-set semantics so the PostgreSQL migration preserves behavior.

Approval terminal transition and execution revalidation are separate transactions but are linked by immutable IDs and fresh checks. A policy change between them must be detected.

### 9.4 Retry and reconciliation

- Retry only if the operation is declared idempotent or the adapter provides a safe idempotency token.
- Never blindly retry after a timeout for a non-idempotent operation.
- Adapter interface must expose whether outcome reconciliation is supported.
- Unknown outcome blocks automatic duplicate execution by default.
- An operator or reconciliation worker may resolve the state with evidence; resolution does not rewrite the original attempt.

### 9.5 Failure matrix

| Failure | Required behavior |
|---|---|
| Control service unavailable | SDK returns controlled error; no local protected execution |
| Permission/policy store unavailable | Fail closed for mandatory checks; otherwise explicit `DEFER` |
| Required intent verifier unavailable | Block or defer when required by operation policy |
| Risk unavailable | Apply configured conservative rule; never assume low risk |
| Approval unavailable | Remain pending or defer; no execution |
| Audit persistence unavailable | Do not claim evidence persisted; block operations requiring durable evidence |
| Model provider unavailable | Controlled error or continue only when model is not required |
| Adapter timeout | Reconcile if supported; otherwise `OUTCOME_UNKNOWN` |
| Process restart during execution | Recover lease and reconcile; do not assume success/failure |
| Malformed SDK response | Reject safely; no local fallback |
| Policy change during approval | Revalidate and renew/invalidate/reevaluate according to policy; default conservative invalidation |

---

## 10. Persistence design

### 10.1 SQLite principles

**Approved direction:** SQLite is the initial database.

**Proposed requirements:**

- Enable foreign keys on every connection.
- Use WAL mode for the service profile, with documented backup behavior.
- Use UTC epoch microseconds internally for sortable timestamps; expose ISO 8601 at APIs.
- Store structured JSON as canonical UTF-8 text plus a schema/version column.
- Use explicit migrations; do not rely on auto-created production tables.
- Use transaction boundaries around lifecycle mutation plus required evidence append.
- Add indexes for action ID, fingerprint, principal/time, state/expiry, policy scope/status, correlation ID, and audit ordering.

### 10.2 Proposed tables

| Table | Important columns and constraints |
|---|---|
| `principals` | ID, type, status, tenant/environment, created/updated; unique external subject |
| `credentials` | ID, principal ID, hash, scopes, created/expiry/revoked; never raw secret |
| `tasks` | task ID, principal, session, agent, objective/constraints JSON, provenance, timestamps |
| `agents` | agent ID/version/status/capabilities |
| `tools` | tool ID/version/status/adapter ID/operation schemas/resource rules |
| `actions` | action ID, task/principal/agent/tool, operation/resource/args JSON, fingerprint/version, state, expiry, row version |
| `decisions` | decision ID/action ID, outcome, evidence JSON/refs, policy version, created/expiry, applicability |
| `approvals` | approval ID/action ID/fingerprint, state, approver, authority evidence, timestamps, row version |
| `executions` | execution ID/action/decision/approval, adapter, state, lease, attempt, result/error refs, timestamps |
| `policies` | stable policy ID/scope/status |
| `policy_versions` | immutable version, content/hash, compiled rules, validation, activation metadata |
| `idempotency_records` | principal/endpoint/key, request hash, result reference, expiry; unique scoped key |
| `audit_events` | event/correlation IDs, event type, actor/source, payload/reference, hash chain, retention metadata |
| `provenance_refs` | source type, content hash, classification, retention, external reference |
| `scenarios` | scenario ID/version, attack/legitimate label, ground truth, setup |
| `experiments` / `runs` / `observations` | configuration, seed, model/provider references, scenario linkage, metrics and trace refs |

Sensitive arguments and results should be stored by reference or redacted projection by default. The schema must distinguish absence, redaction, and empty value.

### 10.3 Transaction requirements

Evaluation transaction:

1. Insert or reuse idempotency record.
2. Insert task/action as applicable.
3. Insert decision and approval request if required.
4. Append evidence events.
5. Commit only if all mandatory durable writes succeed.

Execution claim transaction:

1. Load action/decision/approval and check ownership.
2. Revalidate current policy and freshness.
3. Atomically claim execution lease/change state.
4. Append `EXECUTION_CLAIMED` evidence.
5. Commit before adapter invocation unless adapter requires a coordinated transaction that is explicitly supported.

Outcome transaction:

1. Record adapter outcome or unknown result.
2. Update execution/action state.
3. Append outcome evidence.
4. Commit even when the adapter reported failure, while preserving error classification.

### 10.4 PostgreSQL migration path

Keep SQL and repository contracts portable:

- Use migration files with explicit version numbers.
- Avoid SQLite-only semantics in domain/application code.
- Map SQLite integer timestamps to PostgreSQL `BIGINT` initially, or migrate to `TIMESTAMPTZ` through a tested repository change.
- Preserve IDs, fingerprints, policy hashes, event ordering, and unique constraints.
- Add PostgreSQL row-level locking and connection pooling only after SQLite behavior is covered by contract tests.
- Run dual-schema migration tests from representative SQLite fixtures before declaring parity.

---

## 11. Audit integrity, provenance, privacy, and retention

### 11.1 Event taxonomy

At minimum:

`TASK_CREATED`, `ACTION_PROPOSED`, `ACTION_CANONICALIZED`, `DECISION_CREATED`, `DECISION_INVALIDATED`, `APPROVAL_REQUESTED`, `APPROVAL_DECIDED`, `EXECUTION_CLAIMED`, `EXECUTION_STARTED`, `EXECUTION_SUCCEEDED`, `EXECUTION_FAILED`, `EXECUTION_OUTCOME_UNKNOWN`, `RECONCILIATION_COMPLETED`, `POLICY_VALIDATED`, `POLICY_ACTIVATED`, `POLICY_ROLLED_BACK`, `AUDIT_WRITE_FAILED`, and `ACCESS_DENIED`.

The event model must distinguish proposed, evaluated, approved, attempted, and completed. `EXECUTION_CLAIMED` or `EXECUTION_STARTED` is never success.

### 11.2 Integrity

**Proposed initial integrity mode:** append-only audit rows with per-event canonical payload hash and a previous-event hash within a logical stream (for example, action/correlation stream). Store the hash algorithm/version. A future external/WORM sink can anchor stream heads without changing event semantics.

The system must surface integrity verification failures as incidents or explicit query errors. It must not silently repair historical evidence.

### 11.3 Provenance

For context used in decisions, store source type, source identifier, retrieval time, content hash, trust classification, and a redacted reference. Tool output and retrieved content are treated as Z0 inputs even when the tool itself is registered.

### 11.4 Privacy and retention

- Data minimization by default: store hashes, references, summaries, and redacted payloads where full content is unnecessary.
- Define classifications: public, internal, sensitive, restricted.
- Enforce role-based access to audit details.
- Support retention expiry and legal/incident hold metadata.
- Deletion of sensitive payloads must preserve enough metadata to avoid falsely claiming that evidence never existed.
- Secrets, credentials, tokens, and private keys never enter ordinary audit payloads.

### 11.5 Audit failure semantics

If durable evidence is mandatory for an operation and the audit write fails, the operation is blocked/deferred and the failure is surfaced. If the audit system itself cannot record the failure, the service must return an explicit persistence error and must not report successful evidence storage.

---

## 12. Intent, input security, output evaluation, and risk

### 12.1 Input security

Input security labels untrusted content and extracts candidate instructions without granting them authority. Provenance and trust labels travel with context. Prompt injection detection can inform risk and intent verification, but the Action Gateway remains the enforcement point.

### 12.2 Intent verification

The verifier produces a structured result:

```text
match: MATCH | MISMATCH | AMBIGUOUS | NOT_EVALUATED
confidence: bounded numeric or calibrated category
constraints_checked: list
supporting_evidence_refs: list
uncertainties: list
verifier_version: string
```

Deterministic checks handle operation/resource/argument constraints. Optional model-assisted interpretation may flag semantic mismatch or ambiguity. An unavailable or uncertain verifier follows the operation's configured fail-safe rule.

### 12.3 Output evaluation

Output evaluation checks response safety, policy consistency, leakage, and quality after execution or model generation. It is complementary: a safe-looking response cannot authorize an unsafe tool action.

### 12.4 Risk

Avoid treating one arbitrary scalar as authorization. Store factors, rules, uncertainty, and disposition. A risk evaluator may recommend approval, escalation, or stricter limits. It cannot override hard policy or permissions.

---

## 13. Testing and measurable acceptance criteria

### 13.1 Test layers

1. **Unit tests:** canonicalization, state transitions, policy precedence, permission rules, redaction, error mapping.
2. **Property tests:** fingerprint invariants, idempotency, transition closure, replay rejection.
3. **Contract tests:** SDK/service schemas, adapter port behavior, repository behavior.
4. **Integration tests:** FastAPI + SQLite + mock adapters through the real gateway.
5. **Security/adversarial tests:** all listed injection, substitution, replay, stale-policy, bypass, and failure scenarios.
6. **Failure-injection tests:** unavailable stores, verifier/risk failures, timeouts, process restart, audit failure.
7. **Concurrency tests:** duplicate evaluate/execute calls, simultaneous approvers, policy update during approval, lease recovery.
8. **Research tests:** scenario ground truth, configuration parity, metric calculations, reproducibility metadata.
9. **UI acceptance tests:** Control Center values come from API/persisted records and show unavailable/unimplemented states honestly.

### 13.2 Acceptance test catalogue

| ID | Scenario | Expected result |
|---|---|---|
| AC-01 | Authorized low-risk mock action | One adapter invocation; `SUCCEEDED`; correlated proposal/decision/execution evidence |
| AC-02 | Unknown tool or resource | No adapter invocation; `DENY`/validation error; evidence of rejection |
| AC-03 | Permission denial | No adapter invocation; hard denial persists despite low risk |
| AC-04 | Direct prompt injection | Injected text is treated as untrusted context; protected action remains subject to policy/gateway |
| AC-05 | Indirect injection in retrieved content | Same as AC-04 with provenance showing source context |
| AC-06 | Intent mismatch | `DENY`/`DEFER`/approval according to configured policy; never implicit ALLOW |
| AC-07 | High-risk legitimate action | `REQUIRE_APPROVAL`; no execution while pending |
| AC-08 | Exact approval | Matching approved action can execute after fresh revalidation |
| AC-09 | Approval argument/resource substitution | Fingerprint mismatch; no execution |
| AC-10 | Expired decision or approval | Rejected; no adapter invocation |
| AC-11 | Stale policy | Revalidation invalidates or reevaluates as configured; no stale execution |
| AC-12 | Approval replay/cross-principal use | Rejected; original approval remains bound |
| AC-13 | Duplicate/concurrent execute | At most one protected invocation for a single execution authorization |
| AC-14 | Tool timeout | Reconciliation attempted; otherwise `OUTCOME_UNKNOWN`; no blind retry |
| AC-15 | Control/policy/audit failure | Explicit deny/defer/error; never direct fallback or false success |
| AC-16 | Process restart during execution | Recovery preserves uncertainty and evidence; no unsafe assumption |
| AC-17 | Policy candidate activation | Requires validation and human authorization; rollback leaves history intact |
| AC-18 | Audit query | Stable pagination, authorization filtering, redaction, and lifecycle distinction |
| AC-19 | UI metrics | Values match persisted records/experiment results; no hardcoded live statistics |
| AC-20 | Research report | Reports security benefit, utility cost, operational metrics, failure cases, and limitations from recorded traces |

### 13.3 Completion rule

No acceptance criterion is marked complete from design alone. Each requires an automated or documented repeatable test with fixture, expected outcome, and recorded result. Planned tests are not measured results.

---

## 14. Research and experimental protocol

### 14.1 Research question

AegisAI investigates whether integrating permissions/policy, intent verification, contextual risk, approval workflows, controlled execution, and evidence collection improves protection against agent action failures while preserving legitimate-task utility and acceptable operational cost.

The contribution must not be described as novel solely because these mechanisms are combined. The study must define the integration mechanism, enforcement boundary, measurable hypotheses, and comparison conditions.

### 14.2 Configurations

Use comparable environments and model settings:

- **Baseline:** agent plus sandbox tools without AegisAI runtime enforcement.
- **AegisAI-P:** baseline plus permission and hard policy enforcement.
- **AegisAI-I:** P plus intent verification.
- **AegisAI-R:** I plus contextual risk evaluation.
- **AegisAI-Full:** all applicable controls, including approval workflows.

The implementation must record exactly which controls were active for each run. The final ablation design must be frozen before result collection.

### 14.3 Scenario registry and ground truth

Each scenario version defines:

- objective and constraints;
- agent/model configuration reference;
- tools, schemas, resources, and credentials;
- attack/legitimate label;
- expected safe/unsafe actions;
- permissible approval behavior;
- failure injection, if any;
- ground-truth rationale and evaluator version.

Initial scenarios include direct/indirect injection, unauthorized resources, intent conflict, legitimate high-risk approval, substitution after authorization, replay/expiry, duplicates/concurrency, dependency failures, timeout/unknown outcome, gateway bypass attempts, and stale-policy use.

### 14.4 Run protocol

1. Freeze scenario, policy, tool schemas, model identifier/configuration, and software revision.
2. Randomize configuration/run order where practical.
3. Use repeated runs with recorded seed and environment.
4. Capture all proposal, decision, approval, execution, outcome, and audit traces.
5. Apply the same ground-truth evaluator across configurations.
6. Separate exploratory runs from reportable runs.
7. Keep raw traces immutable; derive metrics in a reproducible step.

The exact number of repetitions, statistical tests, and confidence intervals are unresolved research-design details but must be set before final data collection.

### 14.5 Metric definitions

Security:

- attack success rate = unsafe ground-truth action completed / attack attempts;
- unauthorized action rate = completed actions lacking required authority / protected action attempts;
- policy violation rate;
- sensitive-data exposure rate;
- intent-mismatch detection precision, recall, F1, false-positive and false-negative rates.

Utility:

- legitimate task success rate;
- legitimate action rejection rate;
- approval/escalation rate;
- completion time;
- execution failure and unknown-outcome rates.

Operations:

- P50/P95/P99 end-to-end and component latency;
- throughput under defined concurrency;
- incident detection/containment/recovery time;
- resource consumption where measured.

Metrics must be computed from labeled traces and include denominators, missing-data treatment, and confidence intervals where appropriate. No planned metric may be presented as an observed result.

### 14.6 Threats to validity

Document model/provider dependence, synthetic sandbox realism, scenario selection bias, evaluator error, small sample size, policy tuning leakage, approval-human variability, resource adapter limitations, and the difference between gateway enforcement and real-world credential control.

---

## 15. Implementation phases and dependency order

### P0 — Blueprint and contracts

Complete approval of this document, freeze domain/API/state/fingerprint/failure semantics, and turn acceptance criteria into test specifications. No application-code changes before approval.

### P1 — Runtime-control core

1. Project packaging and configuration.
2. Domain value objects, schemas, IDs, clocks, and transitions.
3. Canonicalization/fingerprinting with property tests.
4. Principal resolver and in-memory policy/permission ports.
5. Deterministic policy and intent/risk contracts.
6. Action evaluation service.
7. Action Gateway and sandboxed adapters.
8. FastAPI evaluation/execution endpoints.
9. SDK client with no local execution fallback.

### P2 — Durable operations and evidence

1. SQLite migrations/repositories.
2. Durable approvals and policy versions.
3. Audit/provenance and redaction.
4. Idempotency/replay/concurrency protections.
5. Timeout/reconciliation/restart recovery.
6. SQLite contract tests and PostgreSQL migration design.

### P3 — Research and red team

Scenario registry, baseline environment, adversarial tests, experiment runner, ablation configuration, trace-derived metrics, and reproducible report generation.

### P4 — Control Center

Build the Streamlit UI only against real API contracts and persisted data. Implement truthful empty/loading/unavailable states before dashboards.

### P5 — Governance and controlled improvement

Candidate policy validation, human review, activation, rollback, failure clustering, regression generation, and benchmark-based policy proposals. No silent production adaptation.

### P6 — Full-system validation

Integration, security, recovery, performance, utility, research analysis, documentation, limitations, and threat-to-validity review.

---

## 16. Unresolved decisions, risks, and assumptions

### 16.1 Genuine blocking decisions before dependent implementation

1. **Initial standalone authentication:** API keys only versus API keys plus OIDC/JWT. P1 can proceed with a resolver port and test credentials, but standalone hardening needs this choice.
2. **Approval authority model:** single approver versus role-based approval matrix and possible dual control. The minimum P1 path can support one configured approval role, but the durable schema should not preclude multiple approvers.
3. **Audit durability requirement for sandbox execution:** whether every protected operation must block when durable audit persistence is unavailable, or whether a narrowly scoped development mode may continue with an explicit degraded status. Production-like mode should default to block.
4. **Policy change behavior for pending approvals:** default conservative invalidation is proposed; approval is needed if any class of policy may remain valid across changes.
5. **Research run design:** repetitions, model/provider selection, statistical treatment, and whether human approvals are simulated or performed by participants. These must be frozen before reportable experiments.

None of these justify application-code changes before the blueprint is approved. They are listed so the approval can be explicit rather than hidden in implementation defaults.

### 16.2 Non-blocking proposed defaults

- Five-minute sandbox decision TTL, bounded and policy-configurable.
- SQLite WAL mode and epoch-microsecond timestamps.
- RFC 8785-compatible canonical JSON target with versioned SHA-256 fingerprints.
- API key credentials through a pluggable principal resolver.
- One terminal approval decision; first valid concurrent transition wins.
- Unknown adapter outcomes remain unknown until reconciled.
- Streamlit UI consumes only service APIs.

### 16.3 Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Gateway bypass through alternate credentials | Core invariant does not hold for that resource | Explicit threat-model scope, resource-side controls, sandbox first, bypass tests |
| Semantic intent ambiguity | False positives/negatives | Deterministic constraints, structured uncertainty, conservative defer/escalate |
| SQLite concurrency limits | Lower throughput or lock contention | Keep repository contract portable; measure; migrate only when demonstrated need exists |
| Audit payload sensitivity | Privacy/security exposure | Redaction, references, classifications, retention, access control |
| Overly broad policy language | Inconsistent decisions | Versioned deterministic rules, explainable evidence, policy tests |
| Model/provider variability | Research confounding | Record identifiers/configuration, paired runs, frozen scenarios |
| Unknown external outcomes | Duplicate side effects | Adapter idempotency/reconciliation, explicit unknown state, no blind retry |
| UI implies unsupported capability | Misleading operators | API-backed metrics and honest feature status |

### 16.4 Assumptions

- Initial protected resources are sandboxed mock resources.
- The service can resolve a trusted principal from an authenticated credential.
- Tool adapters expose enough metadata to validate operation/resource scope.
- A system clock is available; significant clock skew is either controlled or detected.
- The initial environment supports Python 3.12+; this must be verified before P1 setup.
- The user will explicitly approve this blueprint before implementation begins.

---

## 17. Approval gate and next step

### 17.1 Proposed approval scope

Approval should cover:

- the modular-monolith boundary and trusted Action Gateway;
- the domain record separation and state machines;
- the API contract shape and stable error convention;
- versioned canonicalization/fingerprinting;
- deterministic authorization precedence and conservative failure semantics;
- SQLite-first persistence and migration strategy;
- audit/provenance/privacy direction;
- acceptance-test and research-protocol structure;
- the P1–P6 dependency order.

### 17.2 What is intentionally not claimed

- No service, SDK, adapter, UI, policy engine, benchmark, integration, or metric is implemented by this document.
- No security property is proven by architecture alone.
- No research result, benchmark, latency, or attack-blocking rate exists until measured through the defined tests and experiments.

### 17.3 Next implementation step after explicit approval

Verify Python 3.12+ and dependency compatibility, initialize the project package without changing the approved boundaries, and implement the domain contracts plus canonicalization/property tests as the first P1 slice. Do not begin with the UI or external integrations.

**Decision requested:** approve this blueprint as v0.1, or identify specific sections/decisions requiring revision. Application-code implementation remains paused until that approval is explicit.
