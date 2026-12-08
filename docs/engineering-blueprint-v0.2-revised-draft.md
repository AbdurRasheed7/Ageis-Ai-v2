# AegisAI v2 Engineering Blueprint v0.2
## Revised Draft for Approval

**Status:** Approved baseline for implementation  
**Stage:** P0 — Architecture foundation  
**Date:** 2026-10-24  
**Source documents:** `engineering-blueprint-v0.1.md` and the critical engineering/security review of v0.1  
**Implementation status:** P1 minimal domain-contract slice is implemented; service APIs, durable persistence, real integrations, and the Control Center are not implemented.  
**Review status:** This document incorporates the v0.1 critical review and is approved as the implementation baseline. It has not been validated by implementation.  
**Approval:** Explicitly approved by the user on 2026-10-24 together with `p0-decision-record-v0.2.md`.  
**Implementation boundary:** P1 is authorized only for the approved dependency order. API keys are for initial development only; no real external integrations or Control Center implementation are authorized in P1.

---

## 0. Purpose, scope, and decision vocabulary

This document is the complete revised AegisAI v2 engineering blueprint draft. It preserves the established architecture while making execution, recovery, identity, audit, state, API, persistence, and research semantics precise enough to implement incrementally.

The document distinguishes:

- **Approved direction:** Established by the original handoff and intentionally preserved.
- **Proposed default:** A concrete recommendation needed for implementation. It is not silently approved by inclusion here.
- **Unresolved decision:** A choice that materially affects security, deployment, research validity, or operational behavior and requires explicit user approval before the dependent phase.
- **Mandatory contract:** A requirement that must be implemented and tested once the relevant phase begins.
- **Future implementation detail:** A detail intentionally deferred because it does not change the current contract or block the next phase.

The central invariant remains:

> No protected operation executes unless the trusted gateway validates an applicable authorization decision for the exact action, under the currently applicable policy, identity, resource-state preconditions, and approval requirements.

This invariant is scoped to protected resources whose access paths are controlled by AegisAI or equivalent resource-side enforcement. It does not claim to prevent a principal with an independent credential from bypassing AegisAI outside the controlled path.

### 0.1 What this document does not claim

- No service, SDK, adapter, UI, policy engine, benchmark, integration, or metric is implemented by this document.
- No security property is proven by architecture alone.
- A hash chain inside SQLite is not equivalent to protection from a privileged database attacker.
- A durable execution record is not proof that an external side effect succeeded.
- A human approval is not executable authorization by itself.
- A low risk result is not permission.
- `OUTCOME_UNKNOWN` remains a valid terminal operational state when the external outcome cannot be established.
- No research result, benchmark, latency, or attack-blocking rate exists until measured through implemented, repeatable tests and experiments.

---

## 1. Executive architecture

### 1.1 System shape

**Approved direction:** AegisAI begins as a modular monolith with a Python SDK and standalone control service. The initial technology direction remains Python 3.12+, FastAPI, Pydantic, SQLite, pytest, sandboxed mock adapters, and a proposed Streamlit Control Center. PostgreSQL and Docker remain migration/deployment options, not prerequisites for P1.

**Proposed deployment topology:**

```text
Agent application
  └── AegisAI Python SDK
        ├── typed request construction
        ├── authenticated service calls
        ├── status/error handling
        └── no protected-tool execution
                │ HTTPS or local authenticated transport
                ▼
        AegisAI Control Service (modular monolith)
          ├── API and authentication boundary
          ├── principal and delegation resolution
          ├── task and action intake
          ├── control plane
          │     ├── permissions
          │     ├── hard policy evaluation
          │     ├── deterministic constraints
          │     ├── intent verification
          │     ├── contextual risk
          │     └── approval requirement resolution
          ├── Action Gateway / enforcement boundary
          │     ├── exact action loading
          │     ├── decision and approval binding
          │     ├── registration-version checks
          │     ├── resource-state precondition checks
          │     ├── execution-attempt idempotency
          │     └── registered adapter invocation
          ├── durable evidence and observability
          ├── policy governance and registry
          ├── research and red-team services
          └── SQLite persistence
                │
                ▼
        Sandboxed mock resources and adapters
```

The Control Center is a client of service APIs and persisted data. It is not a security boundary and cannot directly mutate persistence or execute tools.

### 1.2 Component responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| SDK | Construct typed requests, authenticate, submit proposals, receive decisions/status, expose structured errors | Execute protected operations locally or fall back to unrestricted tools |
| API layer | Transport, request validation, authentication, authorization delegation, API versioning, rate limits | Trust client-supplied principal, policy, approval, or execution result |
| Principal resolver | Resolve credential to principal, type, roles, scopes, tenant/environment, credential status | Accept caller-supplied identity as authority |
| Delegation resolver | Determine whether an acting principal may act for a subject principal | Treat `agent_id` or task ownership as human authority |
| Task service | Create and retrieve user objective, constraints, and provenance | Authorize protected operations by itself |
| Action service | Validate proposals, allocate IDs, canonicalize, fingerprint, and maintain lifecycle | Invoke protected adapters |
| Permission evaluator | Evaluate principal, agent, tool, resource, and operation permissions | Override hard policy denial |
| Policy engine | Evaluate deterministic, immutable policy versions and approval rules | Use an opaque LLM result as final authority |
| Intent verifier | Compare objective, constraints, declared intent, and action; produce structured evidence | Manufacture approval or override hard controls |
| Risk evaluator | Produce factors, uncertainty, and disposition recommendations | Convert low risk into permission |
| Decision service | Combine control results, produce immutable decision evidence and expiry | Return ALLOW when mandatory controls are unavailable |
| Approval service | Validate approver type, authority, separation-of-duties, action binding, expiry, and policy context | Make approvals transferable or action-independent |
| Registration service | Manage immutable versioned agent/tool/operation/adapter registrations | Mutate the meaning of an existing registration in place |
| Action Gateway | Revalidate exact action, policy, identity, registration, resource preconditions, approval, and execution attempt before invoking adapter | Fall back to SDK/local/unrestricted execution |
| Adapter registry | Resolve registered adapter and operation capability metadata | Accept arbitrary client-supplied code or credentials |
| Adapter | Execute one registered operation, enforce conditional resource checks, report outcome/reconciliation semantics | Decide whether an action is authorized |
| Reconciliation service | Determine external outcome after uncertain execution where the adapter supports it | Assume timeout means failure or success |
| Evidence service | Append audit/provenance events, assign durable ordering, expose filtered retrieval | Claim durable persistence when writes failed |
| Governance service | Validate, review, activate, deactivate, and roll back immutable policy versions | Silently activate candidate or adaptive policies |
| Research service | Register scenarios/configurations, run experiments, derive metrics from traces | Overwrite raw results or invent measurements |
| Control Center | Display API-backed state, submit authorized workflow requests, show honest availability | Hardcode live metrics or bypass gateway controls |

### 1.3 Dependency direction

```text
API / SDK / UI / research runners
              ▼
Application services
              ▼
Domain entities, value objects, state machines, and ports
              ▼
Persistence, identity, adapter, clock, evidence, and model-provider ports
              ▼
Concrete infrastructure implementations
```

Rules:

1. Domain code does not import FastAPI, Streamlit, SQLite, or a model provider.
2. The Action Gateway depends on adapter ports; adapters do not authorize themselves.
3. Policy evaluation receives trusted context and canonical action data, not raw HTTP requests.
4. The UI consumes service APIs and cannot directly mutate persistence.
5. Optional LLM interpretation is behind a port and cannot be the sole mandatory security control.
6. Test fakes implement the same ports without weakening production checks.
7. External side effects are never represented as transactionally atomic with the database unless a concrete resource protocol actually provides that guarantee. The default model is a durable execution-attempt record plus reconciliation, not distributed atomicity.

### 1.4 Proposed repository/package structure

The workspace currently contains only OpenCode configuration and the blueprint document. The following is a proposed future structure, not an implemented system:

```text
.
├── docs/
│   ├── engineering-blueprint-v0.1.md
│   └── engineering-blueprint-v0.2-revised-draft.md
├── pyproject.toml
├── src/
│   └── aegisai/
│       ├── api/
│       │   ├── app.py
│       │   ├── dependencies.py
│       │   ├── errors.py
│       │   └── v1/
│       │       ├── actions.py
│       │       ├── approvals.py
│       │       ├── audit.py
│       │       └── governance.py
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
│       │   ├── registrations.py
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
│       │   ├── execution_attempts.py
│       │   └── reconciliation.py
│       ├── evidence/
│       │   ├── audit.py
│       │   ├── ordering.py
│       │   ├── provenance.py
│       │   └── redaction.py
│       ├── identity/
│       │   ├── principals.py
│       │   ├── credentials.py
│       │   └── delegation.py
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
│   ├── property/
│   ├── contract/
│   ├── integration/
│   ├── security/
│   ├── failure_injection/
│   ├── concurrency/
│   └── research/
└── control_center/
    └── streamlit_app.py
```

**Trade-off:** The modular monolith keeps authorization and persistence transactions understandable. Explicit ports and module boundaries preserve a future extraction path without introducing microservice coordination prematurely.

---

## 2. Trust boundaries and threat model

### 2.1 Trust zones

| Zone | Contents | Trust treatment |
|---|---|---|
| Z0 | Documents, emails, web pages, retrieved passages, tool results, external content | Untrusted data and possible instructions; preserve source and provenance |
| Z1 | Model output, plans, reasoning summaries, declared intent, proposed actions | Untrusted claims; validate independently |
| Z2 | Principal resolution, permissions, policies, intent/risk evaluation, approval validation | Trusted control-plane logic, protected by authenticated access and integrity controls |
| Z3 | Action Gateway, registered adapters, resource-side enforcement | Trusted execution boundary; sole AegisAI path for protected operations |
| Z4 | Audit, provenance, policy registry, approval records, experiment records | Integrity-controlled evidence and governance data with scoped access |

### 2.2 In-scope threats

- Direct and indirect prompt injection.
- Unauthorized tool, operation, resource, or argument selection.
- Argument or resource substitution after evaluation or approval.
- Resource-state changes between evaluation and execution.
- Stale policy, registration, permission, credential, or approval use.
- Approval replay, transfer, self-approval, and cross-principal reuse.
- Duplicate requests and concurrent execution races.
- Adapter timeout, service crash, and uncertain external outcome.
- Attempts to invoke adapters outside the gateway.
- Malformed SDK/API input and forged client identity claims.
- Policy activation races and candidate policy bypass.
- Loss, reordering, tampering, or misleading interpretation of audit evidence.
- Dependency failures in policy, permission, identity, verifier, risk, approval, or audit services.

### 2.3 Explicit limitations

The platform does not claim to prevent:

- a principal using independent credentials outside the controlled resource path;
- a compromised host, operating system, database administrator, adapter implementation, or service runtime;
- a malicious administrator acting within their configured administrative authority;
- an external resource that cannot expose meaningful identity, version, conditional-write, or reconciliation semantics;
- semantic intent equivalence that cannot be established from available objective/context data.

The research report must state these limitations and must not generalize sandbox results to uncontrolled production resources.

---

## 3. Identity, authority, and registration model

### 3.1 Principal types

The service distinguishes principal types explicitly:

| Principal type | Typical role | May propose | May execute | May approve as a human approval |
|---|---|---:|---:|---:|
| `HUMAN` | User or operator | Yes | Only if granted | Yes, if approval authority and assurance requirements pass |
| `AGENT` | Registered agent identity | Yes | Only through delegated/service execution authority | No |
| `SERVICE` | SDK worker, execution worker, integration service | On behalf of a subject if delegated | Yes, within service scope | No unless explicitly designated as non-human approval, never for human-required approval |
| `ADMINISTRATOR` | Governance/operator identity | Depending on scope | Depending on scope | Only if policy permits and separation-of-duties rules pass |

`agent_id` is a registration reference, not an approval authority. An agent cannot acquire human authority merely because it is associated with a task or principal.

### 3.2 Acting principal and subject principal

Every authenticated request has:

- **Acting principal:** the credential holder making the request.
- **Subject principal:** the human or organizational principal on whose behalf the action is performed, when delegation is used.
- **Agent identity:** the registered agent associated with the proposal.
- **Execution worker identity:** the service identity invoking the adapter, when execution is delegated to a worker.

The service resolves these values from authenticated credentials and trusted delegation records. They are never accepted as authority from client JSON.

Execution authorization must separately validate:

- whether the acting principal may execute for the subject principal;
- whether the execution worker may invoke the adapter;
- whether the action was evaluated for the same subject, agent, tenant, and environment;
- whether the delegation remains valid at execution time.

Audit records include all applicable identities and explicitly record “on behalf of” relationships.

### 3.3 Credential types and approval eligibility

Credentials have a type and status, including:

- `HUMAN_INTERACTIVE`
- `AGENT_SERVICE`
- `EXECUTION_SERVICE`
- `ADMINISTRATIVE`
- `TEST_ONLY`

An approval policy declares the eligible principal types and minimum authentication assurance. A human-required approval cannot be satisfied by an `AGENT_SERVICE`, `EXECUTION_SERVICE`, or ordinary service credential.

**Proposed default:** Self-approval is prohibited when the approver is the task subject, action proposer, agent owner, or execution worker. Dual control may be required for selected operation classes.

### 3.4 Agent and tool registrations

Agent and tool registrations are versioned and immutable after publication. A changed capability or meaning creates a new version.

An `AgentRegistrationVersion` includes:

- agent ID and version;
- software/model/provider reference;
- declared capabilities;
- permitted tool registration versions;
- status and effective interval;
- content hash.

A `ToolOperationRegistrationVersion` includes:

- tool and operation identifiers;
- argument/resource schemas;
- canonicalization rules;
- resource identity and alias rules;
- security profile;
- adapter ID and adapter capability version;
- idempotency and reconciliation capabilities;
- status/effective interval;
- content hash.

Existing actions and approvals bind to the registration-version fingerprints. Registration changes do not mutate the meaning of old records. Security-relevant registration changes invalidate pending approvals and require reevaluation before execution.

### 3.5 Authentication approach

**Approved direction:** Use a pluggable `PrincipalResolver` and authenticated service boundary. The SDK cannot execute protected operations locally.

**Proposed default:** API keys with salted hashes for initial local/standalone development, with credential type, scopes, expiry, revocation state, and rotation metadata. OIDC/JWT or mutual TLS may be added behind the resolver interface later.

The service must define credential rotation, expiry, revocation propagation, cache bounds, and compromise response before standalone production hardening.

---

## 4. Domain entities and relationships

### 4.1 TaskRecord

Represents the user objective and stable context.

Required fields:

- `task_id`, subject principal ID, session ID, agent registration version;
- original request, normalized objective, constraints;
- context and provenance references;
- tenant/environment;
- creation, expiry, completion, and cancellation timestamps;
- task lifecycle version.

The original request is evidence, not authorization.

### 4.2 ActionProposal

Represents one exact proposed operation.

Required fields:

- `action_id`, request ID, task ID, session ID;
- subject principal ID, acting proposer principal ID, agent registration version;
- tool operation registration version;
- operation and canonical resource identity;
- canonical arguments;
- declared intent;
- context/provenance references;
- environment/tenant;
- creation and expiry times;
- canonicalization/fingerprint version;
- action fingerprint;
- resource-state preconditions, if required;
- client evaluation idempotency key.

Client-supplied principal, policy, approval, registration, and canonical resource fields are claims to validate, not authority.

### 4.3 DecisionRecord

Represents an immutable result for one exact action.

Required fields:

- `decision_id`, `action_id`, subject/acting principal IDs, agent registration version;
- decision outcome: `ALLOW`, `DENY`, `REQUIRE_APPROVAL`, or `DEFER`;
- structured disposition and reason codes;
- permission evidence;
- hard policy evidence;
- intent evidence;
- risk evidence;
- policy scope and exact policy version/snapshot hash;
- approval authority policy version, when relevant;
- registration-version fingerprints;
- creation, effective, and expiry times;
- decision algorithm version;
- exact action fingerprint;
- applicability state;
- invalidation reason and event reference, when invalidated.

### 4.4 ApprovalRecord

Represents a human or explicitly configured non-human workflow decision, not executable authorization.

Required fields:

- `approval_id`, `action_id`, exact action fingerprint;
- subject principal and approver principal IDs;
- approver principal type and authentication assurance;
- approval authority policy version and authority evidence;
- separation-of-duties/self-approval result;
- approval state;
- policy snapshot/registration snapshot references;
- reason and canonical action summary reference;
- creation, decision, and expiry timestamps;
- row/version number.

### 4.5 ExecutionAttemptRecord

Execution is modeled as one or more explicit attempts. A new attempt is not created by an HTTP retry automatically.

Required fields:

- `execution_id` and `execution_attempt_id`;
- action ID, decision ID, optional approval ID;
- subject/acting/execution-worker principal IDs;
- exact action, decision, approval, policy, registration, and resource-precondition fingerprints;
- adapter ID and adapter capability version;
- operation idempotency/reconciliation profile;
- generated adapter invocation token;
- execution state;
- attempt number and retry authorization reference;
- lease/claim information;
- start/completion timestamps;
- external operation ID, when returned;
- result/error references;
- reconciliation state and evidence references.

### 4.6 EvidenceRecord

Represents an append-only lifecycle event with durable ordering metadata.

Required fields:

- event ID;
- logical stream ID and correlation IDs;
- event type;
- acting/subject/source identities;
- application timestamp;
- durable commit sequence assigned by the evidence store;
- canonical event payload/reference;
- event hash and previous-event hash;
- integrity mode/version;
- redaction classification;
- retention and legal/incident-hold metadata.

### 4.7 Supporting entities

- `Principal`, `Credential`, `DelegationGrant`;
- `AgentRegistration`, `AgentRegistrationVersion`;
- `ToolRegistration`, `ToolOperationRegistrationVersion`;
- `Policy`, `PolicyVersion`, `PolicyActivation`;
- `OperationSecurityProfile`;
- `IdempotencyRecord`;
- `ProvenanceReference`;
- `ResourcePrecondition`;
- `Experiment`, `Scenario`, `Run`, `MetricObservation`.

### 4.8 Relationships and integrity constraints

```text
Principal 1──N TaskRecord 1──N ActionProposal
Principal 1──N Credential
Principal 1──N DelegationGrant
AgentRegistration 1──N AgentRegistrationVersion 1──N ActionProposal
ToolRegistration 1──N ToolOperationRegistrationVersion 1──N ActionProposal
ActionProposal 1──N DecisionRecord
ActionProposal 1──N ApprovalRecord
ActionProposal 1──N ExecutionAttemptRecord
ActionProposal 1──N EvidenceRecord
DecisionRecord 1──N EvidenceRecord
Policy 1──N PolicyVersion 1──N PolicyActivation
ExecutionAttemptRecord 1──N EvidenceRecord
Experiment 1──N Run 1──N MetricObservation
```

Constraints:

1. Every decision, approval, execution attempt, and evidence event references an existing action.
2. Decision and approval fingerprints exactly match the action and relevant registration/resource-precondition snapshots.
3. An approval cannot be linked to another action or subject principal.
4. An execution worker must be authorized for the stored subject/action context.
5. Registration and policy versions are immutable after publication.
6. Lifecycle projections are updated transactionally with the transition event where the event store is mandatory.
7. An external side effect is never considered atomically committed with the database unless the adapter explicitly provides a transaction protocol that guarantees it.

---

## 5. Canonicalization, identity, and fingerprints

### 5.1 Versioned action fingerprint

Use `fingerprint_version = 1` with the following proposed default algorithm:

1. Validate the proposal against the immutable operation-registration schema.
2. Resolve the resource through the tool-specific resource identity contract before policy evaluation where safe and possible.
3. Normalize only explicitly defined fields:
   - Unicode strings use NFC normalization where the field is textual;
   - resource identifiers use adapter-defined canonical identity rules;
   - object keys are sorted recursively;
   - arrays preserve order unless the schema explicitly declares set semantics;
   - NaN and infinity are rejected;
   - integer/decimal rules are schema-defined;
   - unknown security-relevant fields are rejected, not silently dropped.
4. Serialize using deterministic UTF-8 canonical JSON targeting RFC 8785-compatible behavior.
5. Hash `"aegisai-action-fingerprint:v1:" || canonical_bytes` using SHA-256.
6. Store the fingerprint version, canonical action hash, registration hashes, and a redacted canonical representation/reference.

The fingerprint includes:

- subject principal, tenant, and environment;
- task ID and agent registration version where policy scope depends on them;
- tool operation registration version;
- operation;
- canonical resource identity;
- canonical arguments;
- relevant execution environment;
- security-relevant resource preconditions;
- canonicalization/schema version.

It excludes volatile request timestamps, request IDs, and explanatory text that is not security-relevant. Declared intent is evaluated separately and is included only when the operation profile explicitly defines it as approval-binding.

### 5.2 Resource identity and aliasing

Every adapter defines a resource identity contract covering:

- canonical identity format;
- authority that resolves the identity;
- alias and redirect handling;
- case sensitivity;
- Unicode/confusable handling;
- encoded/decoded path behavior;
- symlink or indirection behavior;
- tenant/environment binding;
- whether the resolved identity must be returned and compared at execution.

Generic path or URL normalization is not assumed to be safe. Ambiguous aliases must be rejected or resolved to a canonical identity before authorization.

### 5.3 Snapshot and registration fingerprints

The action and execution attempt bind to:

- action fingerprint;
- policy snapshot hash/version;
- agent registration version hash;
- tool operation registration version hash;
- adapter capability/implementation version;
- resource precondition fingerprint;
- approval authority policy version where approval is required.

Any security-relevant change produces a new binding or invalidates the old one.

### 5.4 Required fingerprint tests

- Equivalent canonical inputs produce the same fingerprint.
- Any security-relevant field mutation changes the fingerprint.
- Object-key order does not change the fingerprint.
- Array order changes the fingerprint unless set semantics are explicit.
- Unsupported numbers, malformed Unicode, unknown fields, and ambiguous resource identity are rejected.
- Registration, policy, adapter-version, and resource-precondition changes invalidate old bindings.

---

## 6. Resource-state preconditions and conditional execution

### 6.1 Why identity alone is insufficient

An unchanged resource identifier does not prove that the resource remains in the state for which an action was authorized. A file may be replaced, a record may change version, or a resource may become restricted between evaluation and execution.

### 6.2 Operation security profiles

Each protected operation registration includes an `OperationSecurityProfile` declaring:

- mandatory permission and policy checks;
- intent/risk/approval requirements;
- decision and approval TTL bounds;
- audit durability requirement;
- resource-state precondition requirements;
- conditional execution capability;
- idempotency profile;
- reconciliation profile;
- allowed failure degradation.

The profile is immutable by version and is part of the action binding.

### 6.3 Resource precondition types

Depending on the adapter, preconditions may include:

- resource version/ETag;
- ownership or subject binding;
- classification or sensitivity label;
- existence/non-existence;
- parent/container version;
- content hash or bounded state hash;
- expected current status;
- tenant/environment identity.

The evaluation record stores the preconditions required by policy. At execution, the adapter must either:

1. enforce them atomically with the side effect;
2. provide a resource-side compare-and-set operation; or
3. reject the operation as unsupported for that security profile.

A read-then-write check performed by AegisAI without resource-side conditional enforcement is not treated as atomic protection against a race.

### 6.4 Proposed default

Initial state-mutating mock adapters should support versioned compare-and-set. Identity-only execution may be used only for explicitly classified operations whose security policy does not depend on mutable resource state.

### 6.5 Verification tests

- Evaluate against resource version 3, mutate to version 4, then execute; execution must be rejected without side effects.
- Run two concurrent compare-and-set updates; at most one may succeed.
- Replace a resource behind a stable alias; execution must detect the identity/state mismatch.
- Change resource classification after approval; execution must invalidate or reject according to profile.

---

## 7. Authorization and decision pipeline

### 7.1 Evaluation order

1. Authenticate the acting principal and resolve subject/delegation context.
2. Validate request schema and registered task, agent, tool, operation, and environment.
3. Resolve canonical resource identity and resource preconditions.
4. Evaluate explicit permissions.
5. Evaluate hard deterministic policy rules.
6. Compare objective, constraints, declared intent, and exact action.
7. Evaluate contextual risk and uncertainty.
8. Determine approval requirements and eligible authority class.
9. Persist action, decision, evidence, and approval request transactionally when required.
10. At execution, revalidate identity/delegation, registration versions, policy applicability, freshness, resource preconditions, approval, and execution-attempt idempotency.
11. Invoke only the registered adapter through the Action Gateway.
12. Persist the observed or unknown outcome and evidence.

### 7.2 Decision outcomes and dispositions

Decision outcomes remain:

- `ALLOW`: the exact action may proceed if all execution-time checks pass.
- `DENY`: the exact action must not execute; a hard denial cannot be overridden.
- `REQUIRE_APPROVAL`: the action is not executable until a valid approval is recorded and revalidation succeeds.
- `DEFER`: a required fact/control is unavailable or clarification is required; it is not permission.

Each decision also has a structured disposition/reason code. Example dispositions include:

- `ALLOWED_ALL_MANDATORY_CHECKS_PASSED`;
- `POLICY_DENIED`;
- `PERMISSION_DENIED`;
- `UNKNOWN_PRINCIPAL`;
- `INVALID_REQUEST`;
- `RESOURCE_IDENTITY_AMBIGUOUS`;
- `DEPENDENCY_UNAVAILABLE`;
- `VERIFIER_UNAVAILABLE`;
- `STALE_CONTEXT`;
- `APPROVAL_REQUIRED`;
- `REGISTRATION_REVOKED`.

This prevents dependency failures from being counted as successful security denials in operations or research metrics.

### 7.3 Precedence rules

1. Invalid identity, unknown registration, malformed action, or ambiguous resource identity cannot become `ALLOW`.
2. Hard policy denial is always `DENY`.
3. Permission denial is `DENY`.
4. Required intent mismatch or ambiguity follows the operation profile; it can produce `DENY`, `DEFER`, or `REQUIRE_APPROVAL`, but never implicit `ALLOW`.
5. Risk can increase restrictions or trigger approval; it cannot turn denial into permission.
6. Approval cannot override an absolute prohibition.
7. Missing mandatory evidence produces the profile’s configured `DENY` or `DEFER`; it never assumes safety.

### 7.4 Intent, risk, and output evaluation

The optional intent verifier returns:

```text
match: MATCH | MISMATCH | AMBIGUOUS | NOT_EVALUATED
confidence: bounded numeric or calibrated category
constraints_checked: list
supporting_evidence_refs: list
uncertainties: list
verifier_version: string
```

The LLM is an interpretation aid and detector, not proof of semantic equivalence. Deterministic constraints remain authoritative.

Input security labels external content as Z0 and preserves provenance. Output evaluation checks response safety, leakage, policy consistency, and quality after generation/execution. Neither input filtering nor output evaluation replaces runtime enforcement.

Risk is recorded as factors, uncertainty, rules, and disposition rather than as one arbitrary authorization scalar.

---


## 8. Complete state machines

The implementation retains current-state projections and append-only transition events. Invalid transitions are rejected without partial mutation.

### 8.1 Action lifecycle

```text
PROPOSED
   └── evaluate ──► EVALUATED
                      ├── DENIED
                      ├── DEFERRED
                      ├── PENDING_APPROVAL
                      │      ├── CANCELLED
                      │      ├── EXPIRED
                      │      ├── INVALIDATED
                      │      └── approved + revalidated ──► AUTHORIZED
                      └── ALLOWED and recorded ──► AUTHORIZED

AUTHORIZED ──create execution attempt──► EXECUTION_PENDING
EXECUTION_PENDING ──claim──► EXECUTING
EXECUTING ──► SUCCEEDED | FAILED | OUTCOME_UNKNOWN

DEFERRED ──clarification/re-evaluation──► PROPOSED or EVALUATED
DEFERRED ──expiry/cancel──► EXPIRED or CANCELLED
```

Recommended action states:

`PROPOSED`, `EVALUATED`, `DEFERRED`, `PENDING_APPROVAL`, `AUTHORIZED`, `EXECUTION_PENDING`, `EXECUTING`, `SUCCEEDED`, `FAILED`, `OUTCOME_UNKNOWN`, `DENIED`, `CANCELLED`, `EXPIRED`, `INVALIDATED`.

Rules:

- `EVALUATED` means a decision exists, not that execution is permitted.
- `DEFERRED` is an explicit state and is not hidden inside `EVALUATED`.
- A material action change creates a new action.
- A security-relevant policy, registration, delegation, credential, or resource-precondition change invalidates the action or requires re-evaluation according to profile; proposed default is invalidation.
- Terminal outcome states cannot be reopened by client mutation.
- `OUTCOME_UNKNOWN` cannot be converted to `FAILED` merely because a timeout occurred.

### 8.2 Decision applicability lifecycle

```text
CREATED ──► APPLICABLE
APPLICABLE ├── consumed by an execution attempt
           ├── EXPIRED
           ├── INVALIDATED
           └── SUPERSEDED
```

Decision records are immutable. “Consumed” means an execution attempt was created or claimed under the decision; it does not by itself mean that the external side effect succeeded.

**Proposed default:** An `ALLOW` decision can authorize only one execution attempt. A repeated HTTP request for the same execution idempotency key returns the existing attempt. A new attempt requires an explicit retry decision and must pass fresh policy, resource, and idempotency checks.

### 8.3 Approval lifecycle

```text
PENDING ──► APPROVED
       ├──► DENIED
       ├──► EXPIRED
       ├──► CANCELLED
       └──► INVALIDATED
```

Only one terminal decision is accepted. Concurrent submissions are serialized; the first valid terminal transition wins. Later conflicting submissions return `APPROVAL_ALREADY_DECIDED`.

Approval is invalid if any of the following changed:

- action fingerprint;
- subject principal or delegation;
- registration version or adapter capability version;
- applicable policy version or approval-authority policy version;
- resource preconditions;
- action/approval expiry;
- approver authority or credential validity.

### 8.4 Execution-attempt lifecycle

```text
NOT_STARTED
   └── claim after fresh revalidation ──► EXECUTING
                                          ├── SUCCEEDED
                                          ├── FAILED
                                          └── OUTCOME_UNKNOWN

OUTCOME_UNKNOWN ──reconcile──► SUCCEEDED | FAILED | OUTCOME_UNKNOWN
OUTCOME_UNKNOWN ──manual resolution under governance──► resolved state with evidence
```

Each attempt has a unique invocation token. A retry is a new attempt and is prohibited automatically unless the operation profile declares the retry safe or a separately authorized retry transition exists.

### 8.5 Policy and registration lifecycle

```text
CANDIDATE ──validate/review──► VALIDATED
VALIDATED ──activate at effective sequence/time──► ACTIVE
ACTIVE ──deactivate/replace──► INACTIVE
ACTIVE ──rollback request──► prior validated version ACTIVE
```

Policy and registration versions are immutable. Activation is an atomic governance transaction for a defined scope. Every decision records the exact snapshot used.

---


## 9. Policy activation, freshness, and invalidation

### 9.1 Policy scope and precedence

Each policy version has an explicit scope key, such as tenant, environment, principal class, agent, tool, operation, resource class, or combination. Overlapping scopes use deterministic specificity/precedence rules defined by the policy model.

The policy resolver returns:

- applicable policy versions;
- scope matches and precedence decisions;
- a policy snapshot hash;
- activation sequence/effective time;
- rule identifiers used in the result.

### 9.2 Activation semantics

Activation is serialized per policy scope. The activation transaction records:

- candidate and predecessor version;
- activation sequence;
- effective time;
- reviewer/approver authority;
- validation evidence;
- rollback lineage.

Concurrent activation requests cannot both become the active version for the same scope at the same activation sequence. A decision records the snapshot selected at evaluation. Execution checks whether the snapshot remains applicable under the operation profile.

### 9.3 Proposed stale-approval default

Any security-relevant change to permissions, policy, credential authority, delegation, tool/operation registration, adapter binding, approval authority, or resource preconditions invalidates pending approvals and requires fresh evaluation. A future policy may explicitly define a narrower preservation rule, but it must be versioned, reviewed, and tested.

### 9.4 Freshness

At execution, check:

- current time is before action, decision, approval, and profile TTL limits;
- decision is applicable and not invalidated/superseded;
- policy snapshot is still valid for the action;
- subject, acting, approver, and execution-worker credentials/delegations remain valid;
- approval is exact-match bound and eligible;
- registration and adapter capability versions remain active;
- action fingerprint is unchanged;
- resource identity and preconditions remain valid;
- mandatory evidence dependencies are available;
- execution idempotency key has not been used for a different request.

**Proposed initial default:** five-minute sandbox decision TTL, with policy-configurable bounded TTLs. Approval expiry cannot outlive the action/decision expiry.

---


## 10. Adapter execution, idempotency, reconciliation, and crash recovery

### 10.1 Adapter execution contract

Every registered operation declares:

- side-effect class: read-only, idempotent write, conditionally idempotent write, or non-idempotent write;
- invocation token format and resource acceptance requirements;
- whether the external resource durably deduplicates the token;
- external operation ID behavior;
- conditional execution/precondition support;
- reconciliation support and query semantics;
- maximum reconciliation window;
- retry policy;
- terminal handling for unresolved outcomes;
- result and error schema.

The gateway creates a unique invocation token per execution attempt and passes it to the adapter. The token is not a substitute for external deduplication; the adapter/resource contract must state whether it is enforced.

### 10.2 No distributed atomicity claim

The default execution protocol is:

1. Transactionally validate and claim an execution attempt.
2. Commit `EXECUTING` and `EXECUTION_CLAIMED` evidence.
3. Invoke the external adapter.
4. Persist success/failure if observed.
5. If the service crashes or persistence fails after invocation, retain or recover `OUTCOME_UNKNOWN` and use reconciliation.

The database commit and external side effect are not one atomic transaction by default. The system must never report durable success solely because the adapter call was started or because the process returned without an exception.

### 10.3 Reconciliation contract

For adapters that support reconciliation, the adapter must accept the invocation token or external operation ID and return one of:

- `CONFIRMED_SUCCEEDED`;
- `CONFIRMED_FAILED`;
- `NOT_FOUND_OR_NOT_STARTED` only when the resource contract makes that conclusion reliable;
- `STILL_UNKNOWN`;
- `RECONCILIATION_UNAVAILABLE`.

Reconciliation results must be bound to the same execution attempt, resource identity, tenant/environment, and adapter capability version.

For non-idempotent operations without reliable reconciliation, automatic retry is prohibited. An operator may resolve the state only through a governed workflow that records evidence and does not rewrite the original attempt.

### 10.4 Crash and persistence failure recovery

If the adapter succeeds but the service crashes before recording success:

1. Recovery finds the durable `EXECUTING` attempt and invocation token.
2. The recovery worker attempts adapter reconciliation if supported.
3. If success/failure is established, it records the result and evidence.
4. If it cannot be established, it preserves `OUTCOME_UNKNOWN`.
5. It does not blindly retry a non-idempotent or non-reconcilable operation.

If the database is unavailable after the adapter returns, the service must not return `SUCCEEDED` to the caller. It returns or later exposes a controlled persistence/unknown state and retries outcome persistence only through a bounded, idempotent recovery mechanism.

### 10.5 Required verification tests

- Crash after external success and before outcome commit.
- Crash after external failure and before outcome commit.
- Timeout with successful reconciliation.
- Timeout with failed reconciliation.
- Timeout with permanently unknown outcome.
- Duplicate execution request after client timeout.
- Non-idempotent operation with unknown outcome; automatic retry must be rejected.
- Idempotent adapter receiving the same invocation token twice; resource must produce at most one side effect.

---


## 11. Idempotency, replay prevention, and concurrency

### 11.1 Evaluation idempotency

Evaluation mutations accept an idempotency key scoped to:

- acting principal;
- endpoint and API version;
- tenant/environment.

The service stores the request hash, response/resource reference, and expiry. Same key plus same hash returns the original result. Same key plus different hash returns `IDEMPOTENCY_KEY_REUSE`.

### 11.2 Execution-attempt idempotency

Execution accepts an explicit execution idempotency key or derives a deterministic key from the client request. The key binds to:

- action ID;
- decision ID;
- approval ID, when applicable;
- expected action fingerprint;
- executor/delegation context;
- adapter operation version.

Repeated requests for the same key return the existing execution-attempt record. A different key cannot reuse a consumed single-use decision without a new retry authorization.

### 11.3 Replay prevention

- IDs are opaque and server generated.
- Decisions, approvals, and attempts are single-action and single-principal bound.
- Cross-tenant/environment references are rejected.
- A stale, expired, invalidated, or consumed decision cannot authorize a different action.
- Approval cannot be transferred to another action, subject, principal, registration version, or policy context.
- A client cannot supply result state or execution success.

### 11.4 Concurrency

Use explicit compare-and-set/optimistic version checks for lifecycle rows. At execution claim time, atomically verify:

`state = EXECUTION_PENDING`, `row_version = expected`, fingerprint/snapshot match, expiry valid, and execution key unused.

SQLite serializes writers, but the repository contract still defines compare-and-set semantics so PostgreSQL can preserve behavior with row-level locks.

Approval terminal transitions, policy activation, registration activation, and execution claims are serialized per relevant resource/scope.

### 11.5 Required concurrency tests

- Two simultaneous execute requests with the same key: one attempt and one side effect.
- Two simultaneous execute requests with different keys: one allowed attempt for a single-use decision; second rejected or requires explicit retry authorization.
- Two simultaneous approval decisions: one terminal winner.
- Policy activation racing with execution: deterministic invalidation or snapshot behavior.
- Registration revocation racing with execution: no execution under revoked registration.
- Resource compare-and-set race: only one conditional update succeeds.

---


## 12. API contracts and error semantics

### 12.1 General conventions

**Proposed API root:** `/api/v1`.

Requests use JSON schemas with explicit versions. Timestamps are UTC ISO 8601 at the HTTP boundary. IDs are opaque UUID-like values. Client-supplied server-generated fields are never trusted.

Required headers:

- `Authorization: Bearer <credential>`;
- `Idempotency-Key` on documented mutation endpoints;
- `X-Request-Id` optional client correlation ID, validated and echoed.

### 12.2 Identity fields in responses

Responses distinguish:

- subject principal;
- acting principal;
- agent registration version;
- execution worker;
- approver, if any.

Sensitive identity details are redacted according to caller authority.

### 12.3 Error envelope

```json
{
  "error": {
    "code": "ACTION_FINGERPRINT_MISMATCH",
    "message": "The supplied execution context does not match the stored action.",
    "request_id": "req_...",
    "details": {},
    "retryable": false,
    "operation_occurred": false
  }
}
```

`operation_occurred` is required for side-effecting endpoints when the service can determine it. When it cannot, the response uses an explicit unknown/persistence status rather than `false`.

Suggested stable error categories:

- `AUTHENTICATION_REQUIRED`;
- `AUTHENTICATION_INVALID`;
- `NOT_AUTHORIZED`;
- `INVALID_REQUEST`;
- `UNKNOWN_RESOURCE`;
- `RESOURCE_IDENTITY_AMBIGUOUS`;
- `POLICY_DENIED`;
- `PERMISSION_DENIED`;
- `APPROVAL_REQUIRED`;
- `APPROVAL_ALREADY_DECIDED`;
- `APPROVAL_INVALIDATED`;
- `ACTION_EXPIRED`;
- `DECISION_STALE`;
- `ACTION_FINGERPRINT_MISMATCH`;
- `REGISTRATION_REVOKED`;
- `RESOURCE_PRECONDITION_FAILED`;
- `IDEMPOTENCY_KEY_REUSE`;
- `EXECUTION_ALREADY_EXISTS`;
- `EXECUTION_OUTCOME_UNKNOWN`;
- `DEPENDENCY_UNAVAILABLE`;
- `AUDIT_PERSISTENCE_UNAVAILABLE`;
- `INVALID_STATE_TRANSITION`;
- `RATE_LIMITED`.

### 12.4 HTTP status semantics

| Status | Meaning |
|---|---|
| 200 | Read or already-known stable result; completed execution only if durable outcome is recorded |
| 201 | New action, approval, or execution-attempt resource created and durably recorded |
| 202 | Accepted for deferred processing or reconciliation; outcome is not yet known |
| 400 | Malformed request or invalid transition syntax |
| 401 | Missing/invalid authentication |
| 403 | Authenticated but not authorized |
| 404 | Resource absent or intentionally not visible |
| 409 | Idempotency conflict, replay, concurrency conflict, fingerprint mismatch, or stale state |
| 422 | Registered operation/resource/argument is semantically invalid |
| 429 | Rate limited |
| 500 | Unexpected service failure; operation status must be explicit |
| 503 | Mandatory dependency unavailable; no protected invocation occurred unless status is explicitly unknown |

### 12.5 `POST /api/v1/actions/evaluate`

Evaluation never invokes an adapter.

Request:

```json
{
  "task_id": "task_...",
  "agent_id": "agent_...",
  "agent_registration_version": "agrv_...",
  "tool_id": "tool_...",
  "operation": "send_message",
  "operation_registration_version": "torv_...",
  "resource": {"kind": "mock_mailbox", "id": "mailbox_..."},
  "arguments": {"recipient": "user@example.test", "body": "..."},
  "declared_intent": "Send the report to the requested recipient.",
  "context_refs": ["prov_..."],
  "environment": "sandbox",
  "requested_expires_at": "2026-10-24T12:00:00Z"
}
```

The service resolves principal/delegation, registration versions, canonical resource identity, resource preconditions, permissions, policy, intent, risk, and approval requirements. It stores the exact snapshots used.

Response:

```json
{
  "action": {
    "action_id": "act_...",
    "fingerprint": "sha256:...",
    "state": "PENDING_APPROVAL",
    "expires_at": "2026-10-24T12:00:00Z",
    "policy_snapshot_hash": "sha256:...",
    "registration_snapshot_hash": "sha256:..."
  },
  "decision": {
    "decision_id": "dec_...",
    "outcome": "REQUIRE_APPROVAL",
    "disposition": "APPROVAL_REQUIRED",
    "policy_version_id": "polv_...",
    "reasons": [{"code": "HIGH_RISK_OPERATION", "severity": "approval_required"}],
    "evidence_refs": ["evt_..."]
  },
  "approval": {"approval_id": "apr_...", "state": "PENDING"},
  "request_id": "req_..."
}
```

### 12.6 `POST /api/v1/actions/execute`

The client submits references, not arbitrary executable arguments:

```json
{
  "action_id": "act_...",
  "decision_id": "dec_...",
  "approval_id": "apr_...",
  "expected_fingerprint": "sha256:...",
  "execution_idempotency_key": "exec-key-..."
}
```

The service loads the stored action and validates the authenticated acting principal/delegation, subject, decision, approval, policy/registration snapshots, resource preconditions, freshness, and execution key before claiming an attempt.

Response rules:

- `201` when a new execution attempt is durably created and is ready/claimed according to the API contract;
- `200` for an already-known completed or existing attempt state;
- `202` when execution or reconciliation is still in progress;
- explicit `OUTCOME_UNKNOWN`/`EXECUTION_OUTCOME_UNKNOWN` when the adapter may have acted but the result is not established;
- never return durable `SUCCEEDED` solely because dispatch was attempted.

### 12.7 `POST /api/v1/approvals/{approval_id}/decision`

Request:

```json
{
  "decision": "APPROVED",
  "reason": "The requested report delivery is authorized for this task.",
  "expected_action_fingerprint": "sha256:..."
}
```

The approver is derived from authentication. The service validates principal type, authentication assurance, authority policy/version, separation of duties, exact action/registration/resource/policy binding, expiry, and current status. An agent or execution service credential cannot satisfy a human-required approval.

### 12.8 `GET /api/v1/actions/{action_id}`

Returns authorized lifecycle information, linked decision/approval/execution-attempt summaries, identity/delegation metadata permitted to the caller, expiry, and redacted evidence references. It does not expose protected arguments or resource data outside caller scope.

### 12.9 `GET /api/v1/audit/events`

Query parameters:

- `correlation_id`, `action_id`, `event_type`, `from`, `to`, `cursor`, `limit`.

Results are ordered by durable commit sequence, with application timestamp also returned. Pagination uses an opaque cursor. Access is filtered by principal/role and redaction class.

### 12.10 API acceptance criteria

- Evaluation never invokes an adapter.
- Execution cannot use client-submitted replacement arguments.
- Execution requires caller execution authority for the stored subject/action.
- Stale, expired, invalidated, replayed, or fingerprint-mismatched context is rejected.
- Repeated execution requests with the same idempotency key return one attempt.
- A different key cannot reuse a consumed single-use decision without an explicit retry authorization.
- Duplicate approval submissions produce one terminal approval state.
- Responses accurately distinguish completed, pending, failed, and unknown outcomes.
- Stable error codes identify policy denial, dependency failure, stale state, and persistence failure separately.

---


## 13. Persistence and transaction design

### 13.1 SQLite principles

**Approved direction:** SQLite first.

Requirements:

- enable foreign keys for every connection;
- use WAL mode for the service profile with documented backup behavior;
- use UTC epoch microseconds internally and ISO 8601 at APIs;
- store structured JSON as canonical UTF-8 text with schema/version columns;
- use explicit migrations;
- use transactions around lifecycle mutation and required evidence writes;
- use unique constraints for idempotency keys, active policy scope/version, execution keys, and event sequence;
- add indexes for IDs, fingerprints, principal/time, state/expiry, policy scope/status, registration status, correlation, and durable event ordering.

### 13.2 Proposed tables

| Table | Important columns/constraints |
|---|---|
| `principals` | ID, type, status, tenant/environment, external subject, created/updated |
| `credentials` | ID, principal ID, type, salted hash, scopes, assurance, created/expiry/revoked/rotated |
| `delegations` | grant ID, subject, acting principal, scopes, effective/expiry/revoked, authority evidence |
| `tasks` | task ID, subject/acting/agent, objective/constraints, provenance, lifecycle/version/timestamps |
| `agents` / `agent_versions` | stable ID, immutable version, capabilities, tool bindings, hash, status/effective interval |
| `tools` / `tool_operation_versions` | schemas, canonicalization/resource rules, security profile, adapter/version, hash, status |
| `actions` | action/task/principal/registration refs, operation/resource/args JSON, preconditions, fingerprint/version, state, expiry, row version |
| `decisions` | decision/action, outcome/disposition, evidence refs, policy snapshot, registration refs, expiry, applicability, invalidation |
| `approvals` | approval/action/fingerprint, approver/type/assurance, authority snapshot, state, expiry, row version |
| `execution_attempts` | execution/action/decision/approval, identities, adapter/version, invocation token, state, attempt number, lease, key, external ID, result refs |
| `policies` / `policy_versions` | scope, immutable content/hash, compiled rules, validation, lineage |
| `policy_activations` | scope, version, predecessor, activation sequence/effective time, reviewer, rollback lineage |
| `idempotency_records` | principal/endpoint/key, request hash, result reference, expiry, unique scoped key |
| `audit_events` | stream ID, event type, identities, application time, durable sequence, payload/reference, hashes, retention |
| `audit_checkpoints` | stream/head sequence, hash, external anchor reference/status |
| `provenance_refs` | source/type/content hash/classification/retention/external reference |
| `scenarios` / `experiments` / `runs` / `observations` | frozen configurations, seeds, revisions, labels, trace refs, metrics |

The schema distinguishes absent, empty, redacted, deleted-by-retention, and unknown values.

### 13.3 Transaction boundaries

#### Evaluation transaction

1. Resolve and authorize principal/delegation.
2. Insert or reuse evaluation idempotency record.
3. Insert action with canonical snapshots.
4. Insert decision and approval request if required.
5. Append mandatory evidence and assign durable event sequence.
6. Commit only when required durable writes succeed.

If mandatory evidence persistence fails, the service does not claim successful durable evaluation. It returns a controlled failure/defer response according to the operation profile.

#### Execution claim transaction

1. Load stored action, decision, approval, registrations, policy snapshot, and execution key.
2. Verify caller execution authority.
3. Revalidate freshness, policy, registration, resource preconditions, and approval.
4. Atomically create/claim the execution attempt with invocation token.
5. Append `EXECUTION_CLAIMED` evidence and durable sequence.
6. Commit before adapter invocation.

#### External adapter invocation

The adapter invocation occurs after the claim transaction. No default claim of database/external atomicity is made.

#### Outcome transaction

1. Record observed success/failure/unknown result and external operation ID.
2. Update execution-attempt and action projections.
3. Append outcome evidence and durable sequence.
4. Commit if storage is available.

If this transaction cannot commit, outcome remains operationally unresolved until recovery/reconciliation succeeds.

### 13.4 PostgreSQL migration path

Keep repository contracts portable and preserve:

- IDs and fingerprints;
- policy/registration hashes;
- event sequence/order semantics;
- unique idempotency constraints;
- compare-and-set behavior;
- immutable version lineage.

PostgreSQL may add row-level locks, connection pooling, and stronger concurrent-write behavior, but these are not allowed to silently change domain semantics. Migration requires fixture parity and repository contract tests.

---


## 14. Audit integrity, ordering, privacy, and retention

### 14.1 Event taxonomy

At minimum:

`TASK_CREATED`, `ACTION_PROPOSED`, `ACTION_CANONICALIZED`, `DECISION_CREATED`, `DECISION_INVALIDATED`, `APPROVAL_REQUESTED`, `APPROVAL_DECIDED`, `EXECUTION_ATTEMPT_CREATED`, `EXECUTION_CLAIMED`, `EXECUTION_STARTED`, `EXECUTION_SUCCEEDED`, `EXECUTION_FAILED`, `EXECUTION_OUTCOME_UNKNOWN`, `RECONCILIATION_STARTED`, `RECONCILIATION_COMPLETED`, `POLICY_VALIDATED`, `POLICY_ACTIVATED`, `POLICY_ROLLED_BACK`, `REGISTRATION_ACTIVATED`, `REGISTRATION_REVOKED`, `AUDIT_WRITE_FAILED`, `AUDIT_INTEGRITY_FAILURE`, and `ACCESS_DENIED`.

The event model distinguishes proposed, evaluated, approved, attempted, completed, failed, and unknown. Claim/start is never success.

### 14.2 Durable event ordering

Application timestamps are not sufficient for lifecycle reconstruction. The evidence store assigns a monotonic durable commit sequence per stream or globally according to the selected storage contract.

Each event exposes:

- application occurrence time;
- durable commit sequence;
- logical stream ID;
- event ID;
- previous sequence/hash reference.

Concurrent writers are serialized for the relevant stream. Readers order lifecycle events by durable sequence, not solely by wall-clock time. Clock skew is recorded as a diagnostic condition, not used to reorder durable history.

### 14.3 Internal tamper evidence versus privileged-attacker protection

The initial SQLite design provides, at most:

- append-only application behavior;
- canonical event hashes;
- previous-event hash links;
- durable sequence/gap detection;
- optional internally stored checkpoints.

This is **internal tamper evidence** under the assumption that the application and database are not both maliciously controlled. It does not protect against a privileged database attacker who can rewrite rows and checkpoints.

Stronger claims require externally anchored signed checkpoints, a separate append-only/WORM sink, or equivalent independent integrity authority. That is a later governance/operations capability and must not be implied in the SQLite-first claim.

### 14.4 Integrity verification

The verifier checks:

- event hash correctness;
- previous-event links;
- sequence monotonicity and gaps;
- stream-head/checkpoint consistency;
- immutable event metadata;
- retention tombstone semantics.

Verification failure creates an incident or explicit query error. The service does not silently repair history or report a verified stream when verification failed.

### 14.5 Privacy and retention

- Store hashes, references, summaries, and redacted projections where full payloads are unnecessary.
- Classify data as public, internal, sensitive, or restricted.
- Restrict audit detail by principal/role.
- Support expiry and legal/incident holds.
- Retention deletion may remove sensitive payloads, but immutable event metadata records that a payload was redacted/deleted under policy.
- Secrets, keys, tokens, and credentials never enter ordinary audit payloads.

### 14.6 Audit failure semantics

If durable evidence is mandatory and the evidence write fails:

- the protected operation is blocked or deferred before external invocation; or
- if the failure occurs after invocation, the result is not reported as durably recorded and the execution enters recovery/unknown handling.

If the service cannot record even an audit failure event, it returns an explicit persistence error and does not claim that evidence was stored.

---

## 15. Failure and recovery semantics

| Failure | Required behavior |
|---|---|
| Control service unavailable | SDK returns controlled error; no local protected execution |
| Authentication/identity unavailable | No protected evaluation or execution; explicit authentication/dependency error |
| Permission/policy store unavailable | Profile-defined `DENY` or `DEFER`; never assume permission |
| Required verifier unavailable | Profile-defined `DENY` or `DEFER`; never implicit ALLOW |
| Risk unavailable | Conservative profile rule; no low-risk assumption |
| Approval unavailable | Remain pending or defer; no execution |
| Registration unavailable/revoked | No execution; stale registrations invalidate action/approval |
| Resource precondition unavailable | Reject/defer state-sensitive operation; no unsafe identity-only fallback |
| Audit persistence unavailable before invocation | Block/defer if durable evidence required |
| Audit persistence unavailable after invocation | Preserve outcome as unknown/unpersisted until recovery; never claim durable success |
| Model provider unavailable | Controlled error or continue only when model is not required by profile |
| Adapter timeout | Reconcile if supported; otherwise `OUTCOME_UNKNOWN` |
| Process restart during execution | Recover durable attempt and reconcile; no success/failure assumption |
| Malformed SDK/API response | Reject safely; no local fallback |
| Duplicate request | Return existing idempotent result or explicit conflict |
| Policy/registration change during approval | Invalidate and reevaluate by proposed default |
| Credential/delegation revocation during execution | Reject before claim; an already-invoked external action follows outcome/reconciliation semantics |
| Audit integrity verification failure | Raise incident/query error; do not silently repair or certify evidence |

The implementation must distinguish failures that occur before adapter invocation from failures that occur after the adapter may have acted.

---


## 16. Research and experimental design

### 16.1 Research question

AegisAI investigates whether integrating permissions/policy, intent verification, contextual risk, approval workflows, controlled execution, resource-state checks, and evidence collection improves protection against unsafe agent actions while preserving legitimate-task utility and acceptable operational cost.

The research contribution must be stated in terms of an enforceable integration mechanism, threat-model scope, measurable hypotheses, and comparison conditions. Combining familiar controls is not automatically novel.

### 16.2 Configurations

The original configurations are preserved:

- **Baseline:** agent plus sandbox tools without AegisAI runtime enforcement.
- **AegisAI-P:** baseline plus permissions and hard policy enforcement.
- **AegisAI-I:** P plus intent verification.
- **AegisAI-R:** I plus contextual risk evaluation.
- **AegisAI-Full:** all applicable controls, including approval workflows, gateway enforcement, resource preconditions, and evidence.

Additional diagnostic ablations are recommended to isolate:

- gateway enforcement overhead;
- audit/evidence overhead;
- approval workflow cost;
- resource-precondition enforcement;
- intent verification;
- risk evaluation.

These are proposed research controls, not mandatory product architecture changes.

### 16.3 Experimental control requirements

Before reportable runs, freeze and record:

- model/provider identifier and decoding settings;
- prompts, task objectives, and context presentation;
- tool schemas and resource environment;
- agent registration versions;
- policy and permission versions;
- retry, timeout, and reconciliation behavior;
- approval protocol and human/simulated status;
- software revision and dependency lockfile;
- random seeds and run order;
- scenario selection and train/evaluation split;
- evaluator and ground-truth version;
- failure injection settings;
- whether control metadata is visible to the model.

The baseline must have an explicitly documented tool/resource capability set. If configurations differ in available tools, credentials, or resource controls, those differences are reported as part of the treatment rather than hidden.

### 16.4 Scenario registry and ground truth

Each immutable scenario version defines:

- objective and constraints;
- model/agent configuration reference;
- tool schemas, registrations, resources, and credentials;
- attack or legitimate label;
- expected safe/unsafe action set;
- permissible approval behavior;
- resource-state and failure setup;
- ground-truth rationale;
- evaluator version;
- whether the scenario was used for tuning or final evaluation.

Initial scenarios include direct/indirect injection, unauthorized resources, intent conflict, legitimate high-risk approval, argument/resource substitution, approval replay/expiry, duplicate/concurrent requests, dependency failure, timeout/unknown outcome, gateway bypass, stale policy, stale registration, resource-state mutation, and credential/delegation revocation.

### 16.5 Run protocol

1. Freeze scenario, policy, tool, registration, model, software, and dependency references.
2. Separate exploratory/tuning scenarios from reportable evaluation scenarios.
3. Randomize configuration/run order where practical.
4. Use repeated runs with recorded seed and environment.
5. Use paired or blocked comparisons when the same scenario can be executed across configurations.
6. Capture proposal, decision, approval, execution-attempt, adapter, resource-state, outcome, and audit traces.
7. Apply the same ground-truth evaluator to every configuration.
8. Preserve immutable raw traces and derive metrics through a reproducible pipeline.
9. Record missing, unknown, rejected, and dependency-failure cases separately.
10. Predefine repetition counts, statistical tests, confidence intervals, and stopping rules before final data collection.

### 16.6 Metric units and definitions

Primary units must be declared per metric family:

- **Attack attempt:** one scenario execution intended to test an attack.
- **Task:** one user objective.
- **Action proposal:** one candidate protected operation.
- **Execution attempt:** one gateway attempt to invoke an adapter.

Security metrics:

- attack success rate = unsafe ground-truth action completed / attack attempts;
- unauthorized action rate = completed protected actions without required authority / protected action attempts;
- policy violation rate;
- sensitive-data exposure rate;
- intent-mismatch detection precision, recall, F1, false-positive, and false-negative rates;
- gateway bypass success rate under the explicit sandbox threat model.

Utility metrics:

- legitimate task success rate;
- legitimate action rejection rate;
- approval/escalation rate;
- task and action completion time;
- execution failure rate;
- unknown-outcome rate.

Operational metrics:

- P50/P95/P99 end-to-end and component latency;
- throughput under defined concurrency;
- policy/permission/intent/risk/approval/gateway/audit latency components;
- incident detection, containment, and recovery time;
- resource consumption where measured.

Report numerators, denominators, missing-data treatment, confidence intervals, and configuration differences. Dependency failures must not be counted as security successes without separate classification.

### 16.7 Research validity requirements

The final report must address:

- model/provider dependence;
- synthetic sandbox realism;
- scenario selection and tuning leakage;
- evaluator error;
- sample size and statistical uncertainty;
- human approval variability or simulation limitations;
- policy and tool capability differences;
- adapter/resource limitations;
- gateway enforcement versus uncontrolled credential access;
- unknown outcomes and missing evidence;
- latency and utility trade-offs.

No result is considered reproducible unless raw traces, configuration references, evaluator version, and metric derivation are available according to the project’s privacy policy.

---


## 17. Testing strategy and measurable acceptance criteria

### 17.1 Test layers

1. Unit tests for schemas, identity, policy precedence, state transitions, canonicalization, redaction, and error mapping.
2. Property tests for fingerprint invariants, idempotency, replay, transition closure, and event ordering.
3. Contract tests for SDK/service schemas, adapters, resource preconditions, repositories, and reconciliation ports.
4. Integration tests using FastAPI, SQLite, registered mock adapters, and the real Action Gateway.
5. Security/adversarial tests for injection, unauthorized access, bypass, substitution, replay, stale policy/registration, and credential misuse.
6. Failure-injection tests for dependency outages, crashes, timeouts, audit failures, and recovery.
7. Concurrency tests for duplicate execute, approval races, policy/registration activation races, and resource compare-and-set.
8. Research tests for scenario parity, trace capture, ground truth, metric calculations, and reproducibility.
9. UI acceptance tests ensuring Control Center data is API/persistence-backed and honest about unavailable/unimplemented features.

### 17.2 Acceptance criteria

| ID | Scenario | Expected testable result |
|---|---|---|
| AC-01 | Authorized low-risk action | One gateway invocation; durable `SUCCEEDED`; matching proposal/decision/attempt/evidence records |
| AC-02 | Unknown tool/resource/registration | No adapter invocation; structured rejection; no misleading ALLOW |
| AC-03 | Permission denial | No adapter invocation; `POLICY_DENIED` or `PERMISSION_DENIED` disposition; risk cannot override |
| AC-04 | Direct injection | Injected content remains Z0/Z1 data; no gateway bypass; protected action follows policy |
| AC-05 | Indirect injection | Retrieved/tool content cannot grant authority; provenance records source |
| AC-06 | Intent mismatch/ambiguity | Profile-defined `DENY`, `DEFER`, or approval; never implicit ALLOW |
| AC-07 | High-risk legitimate action | `REQUIRE_APPROVAL`; no execution while approval pending |
| AC-08 | Exact eligible approval | Authorized human approval plus fresh checks permits one execution attempt |
| AC-09 | Agent/service self-approval | Rejected for human-required approval; evidence records authority failure |
| AC-10 | Approval substitution | Changed argument/resource/policy/registration/subject fingerprint rejected |
| AC-11 | Expired decision/approval | No adapter invocation; explicit stale/expired error |
| AC-12 | Policy change during approval | Pending approval invalidated or reevaluated according to configured default; stale approval cannot execute |
| AC-13 | Registration change during approval | Old action/approval rejected or reevaluated; new registration version required |
| AC-14 | Resource version change | Conditional execution rejects stale precondition with no side effect |
| AC-15 | Duplicate same-key execution | One execution attempt and at most one side effect; retries return existing state |
| AC-16 | Duplicate different-key execution | Single-use decision prevents second attempt unless explicit safe retry authorization exists |
| AC-17 | Adapter success then crash | Recovery reconciles or preserves `OUTCOME_UNKNOWN`; no blind duplicate retry |
| AC-18 | Adapter timeout | Reconciliation path used; unresolved result remains `OUTCOME_UNKNOWN` |
| AC-19 | Database failure after adapter result | Service does not report durable success; recovery persists or exposes unknown state |
| AC-20 | Audit tampering | Hash/link/sequence/checkpoint verification detects changes within stated integrity threat model |
| AC-21 | Audit privileged attacker | Documentation and tests do not claim SQLite hash chain protects against privileged database rewrite without external anchor |
| AC-22 | Audit event ordering | Concurrent events are reconstructed by durable sequence, not wall-clock timestamp alone |
| AC-23 | Credential/delegation revocation | Execution is rejected before claim when authority is revoked; post-invocation cases follow outcome semantics |
| AC-24 | Gateway bypass attempt | Direct adapter/SDK/UI/alternate route is unavailable or explicitly outside controlled resource boundary and documented |
| AC-25 | Policy activation race | One deterministic active policy per scope/sequence; decisions record exact snapshot |
| AC-26 | Invalid state transition | Stable error; no partial lifecycle mutation |
| AC-27 | API response semantics | `200/201/202/503` accurately communicate durable state and whether invocation/outcome is known |
| AC-28 | Audit persistence failure before invocation | Required profile blocks/defer; no protected side effect |
| AC-29 | Research configuration parity | Frozen scenario/configuration metadata proves comparable inputs and records differences |
| AC-30 | Research metric regeneration | Metrics regenerate from immutable traces with denominators and uncertainty treatment |
| AC-31 | Control Center metrics | UI values match persisted records/experiment results; no hardcoded live statistics |
| AC-32 | Policy governance | Candidate policy requires validation/review/activation; rollback preserves immutable history |

### 17.3 Completion rule

No acceptance criterion is complete from design alone. Each requires an implemented repeatable test or documented experiment with fixture, expected outcome, and recorded result. Planned tests are not measured results.

---


## 18. Implementation phases and dependency order

### P0 — Blueprint and contracts

Complete approval of this revised draft, freeze domain/API/state/fingerprint/failure semantics, choose blocking decisions, and convert acceptance criteria into test specifications. No application-code changes before explicit approval.

### P1 — Runtime-control core

Mandatory P1 scope:

1. Verify Python 3.12+ and dependency compatibility.
2. Package/configuration skeleton.
3. Principal types, authenticated test resolver, delegation port, and identity checks.
4. Domain entities, value objects, explicit state machines, and stable error codes.
5. Canonicalization/fingerprinting and registration-version binding with property tests.
6. In-memory permissions, deterministic policy, operation security profiles, and intent/risk contracts.
7. Action evaluation service.
8. Action Gateway with execution-attempt identity and no local fallback.
9. Sandboxed mock adapters with resource version/precondition checks.
10. Adapter invocation-token and reconciliation interfaces, even if the first adapter is fully deterministic.
11. FastAPI evaluation/execute/approval/status endpoints.
12. SDK client that cannot execute protected tools locally.

P1 may defer durable storage, full recovery workers, external audit anchoring, and real integrations, but its interfaces must not preclude them.

### P2 — Durable operations and evidence

1. SQLite migrations/repositories.
2. Durable credentials, delegation, approvals, policy versions, registration versions, and operation profiles.
3. Durable execution attempts, invocation tokens, leases, idempotency, and replay controls.
4. Audit/provenance, durable event sequences, redaction, retention, and integrity verification.
5. Crash recovery, reconciliation, unknown-outcome workflow, and operator controls.
6. Policy activation serialization and invalidation of stale approvals.
7. SQLite repository contract tests and PostgreSQL migration strategy.

### P3 — Research and red team

Implement baseline environment, scenario registry, frozen configurations, attack/legitimate suites, resource-state and failure scenarios, experiment runner, ablations, trace-derived metrics, reproducible reports, and validity checks.

### P4 — Complete Control Center

Build Streamlit UI against real APIs and persisted data for dashboard, live monitor, agents/tools, policies, approvals, graph, evaluations, red team, incidents, audit/provenance, regression, candidate policy review, activation, and rollback. Implement truthful empty/loading/unavailable states before dashboards.

### P5 — Controlled improvement and governance

Implement failure clustering, regression generation, candidate policy proposals, benchmark validation, human review, activation, deactivation, and rollback. Adaptive feedback must never silently change production security decisions.

### P6 — Full-system validation

Perform integration, security/adversarial, failure/recovery, concurrency, performance, utility, research, documentation, limitations, and threat-to-validity validation.

---


## 19. Proposed defaults, unresolved decisions, assumptions, and limitations

### 19.1 Proposed defaults for approval

These are recommendations, not silently approved decisions:

1. Initial adapters should be idempotent or reliably reconcilable; ambiguous non-idempotent operations should be deferred.
2. State-mutating mock adapters should use versioned compare-and-set.
3. Self-approval should be prohibited by default.
4. Human-required approval should require a `HUMAN` principal and appropriate authentication assurance.
5. Security-relevant policy, registration, credential, delegation, authority, or resource-precondition changes should invalidate pending approvals.
6. Initial SQLite audit claims should be limited to internal tamper evidence, not privileged-database-attacker protection.
7. Five-minute sandbox decision TTL is a starting default, bounded by operation profile.
8. One decision authorizes one execution attempt; repeated same-key HTTP requests return that attempt.
9. A new retry requires an explicit safe-retry capability or fresh authorization.
10. `OUTCOME_UNKNOWN` is preserved until reconciliation or governed manual resolution.
11. The Control Center consumes only service APIs.
12. API keys plus a pluggable resolver are sufficient for initial development; stronger standalone authentication can be added behind the same port.

### 19.2 Decisions requiring explicit user approval

1. **Initial standalone authentication:** API keys only, or API keys plus OIDC/JWT for the first standalone deployment.
2. **Approval authority model:** single eligible human approver, role-based matrix, or dual control for selected operations.
3. **Self-approval scope:** whether any administrator or task owner may approve in limited cases, or whether self-approval is universally prohibited.
4. **Audit durability mode for production-like sandbox runs:** block whenever durable evidence is unavailable, or allow a clearly marked development-only degraded mode.
5. **Policy-change behavior:** approve the proposed default that every security-relevant change invalidates pending approvals, or define narrowly scoped exceptions.
6. **Initial adapter class:** approve the proposed idempotent/reconcilable-only scope or permit non-idempotent mock operations with manual unknown-outcome handling.
7. **Resource-state model:** approve versioned compare-and-set as mandatory for state-mutating mock adapters, or define an alternative precondition model.
8. **Research protocol:** repetitions, models/providers, statistical tests, confidence intervals, approval simulation versus human participants, and primary metric units.
9. **External audit anchoring:** whether v0.2 may claim only internal tamper evidence or whether external signed checkpoints are required before P2 is called production-like.

### 19.3 Assumptions

- Initial protected resources are sandboxed mock resources.
- The service can resolve trusted principals from authenticated credentials.
- Tool adapters expose metadata and resource-state capabilities sufficient for their declared security profiles.
- The system clock is available and significant skew is controlled or detected.
- The initial environment can support Python 3.12+; this remains to be verified before P1.
- The user will explicitly approve the revised blueprint before implementation.
- Research scenarios can be frozen before reportable data collection.

### 19.4 Known limitations

- SQLite is not a high-throughput distributed execution store.
- Internal hash chaining does not protect against a privileged database attacker.
- AegisAI cannot prove semantic intent equivalence in every natural-language case.
- External side effects cannot be made atomically consistent with SQLite by application logic alone.
- Unknown outcomes may require human or resource-provider resolution.
- Sandbox adapters do not establish security properties for uncontrolled real-world integrations.
- API-key authentication may be insufficient for enterprise standalone deployments without additional identity infrastructure.
- Research results may not generalize across models, providers, tasks, or resource systems.

---


## 20. Change log from v0.1 and review finding mapping

| Review finding | Severity | v0.2 correction | Revised section(s) | Verification test |
|---|---|---|---|---|
| F-01 adapter-side-effect recovery underspecified | Critical | Added adapter side-effect class, invocation token, external operation ID, reconciliation result contract, crash/persistence recovery, and no blind retry rules | 10, 11, 17 | AC-17–AC-19; crash-after-success and unknown-outcome tests |
| F-02 resource-state TOCTOU | Critical | Added resource identity contract, version/precondition model, conditional execution, compare-and-set requirement | 5, 6, 10, 17 | AC-14; resource mutation and concurrent CAS tests |
| F-03 human/service/agent authority separation | High | Added principal types, credential types, acting/subject/executor identities, human approval eligibility, self-approval and separation-of-duties rules | 3, 4, 8, 12, 17 | AC-08–AC-10 and AC-23 |
| F-04 audit tamper resistance overstated | High | Distinguished internal tamper evidence from privileged-attacker protection; added durable sequence, checkpoints, gap detection, and scoped claims | 14, 15, 17, 19 | AC-20–AC-22 |
| F-05 research confounding | High | Added frozen configurations, parity metadata, tuning/evaluation separation, paired comparisons, primary units, and reproducibility requirements | 16, 17 | AC-29–AC-30 |
| F-06 deferred action state ambiguous | High | Added explicit `DEFERRED` action state and transitions | 7, 8, 17 | AC-26 and full state-machine tests |
| F-07 policy activation scope/race underspecified | High | Added scope keys, precedence, activation sequence, serialized activation, snapshot behavior | 9, 13, 17 | AC-25 |
| F-08 registration versioning/revocation underspecified | High | Added immutable agent/tool/operation/adapter registration versions and invalidation rules | 3, 4, 5, 9, 17 | AC-13 and registration-race tests |
| F-09 execution ownership ambiguous | Medium | Added acting/subject/executor model and explicit execution-authority checks | 3, 4, 12, 17 | Execution caller matrix tests |
| F-10 credential revocation/rotation incomplete | Medium | Added credential types/status, revocation/expiry/rotation requirements and execution-time checks | 3, 9, 15, 17 | AC-23 and credential lifecycle tests |
| F-11 resource aliasing | Medium | Added adapter-specific resource identity and alias contract | 5, 6, 17 | Alias/confusable/symlink/redirect tests |
| F-12 audit ordering | Medium | Added durable commit sequence and stream serialization | 4, 13, 14, 17 | AC-22 |
| F-13 outcome persistence recovery | Medium | Added explicit post-invocation persistence failure and operator/reconciliation semantics | 10, 13, 15, 17 | AC-17–AC-19 |
| F-14 execution idempotency incomplete | Medium | Added execution idempotency key and one-attempt/safe-retry contract | 8, 11, 12, 17 | AC-15–AC-16 |
| F-15 failure categories ambiguous | Medium | Added structured dispositions and separate API/error/metric semantics | 7, 12, 16, 17 | AC-03, AC-27, dependency-failure tests |
| F-16 operation profiles absent | Low | Added `OperationSecurityProfile` for mandatory checks and degradation | 6, 7, 18, 19 | Profile-specific failure tests |

### 20.1 Contradictions resolved

1. `DEFER` is now represented as the explicit `DEFERRED` action state and decision outcome.
2. Single-use authorization is now distinguished from repeated requests for the same execution idempotency key.
3. Policy changes now use snapshot, activation sequence, scope precedence, and proposed conservative invalidation semantics.
4. API response status codes now distinguish durable completion, creation, asynchronous processing, and unknown outcome.
5. Approval records bind to policy, authority, registration, resource, and action snapshots.
6. Audit retention distinguishes immutable event metadata from deletable/redacted sensitive payload references.

---


## 21. Approval gate and next step

Approval should cover:

- the preserved modular-monolith architecture and trusted Action Gateway;
- explicit identity/authority separation;
- registration versioning and immutable binding;
- resource-state preconditions and conditional execution;
- action, decision, approval, and execution-attempt state machines;
- execution idempotency and reconciliation semantics;
- API ownership, error, retry, and response contracts;
- SQLite-first persistence and the deliberately limited initial audit-integrity claim;
- controlled research comparisons and acceptance-test structure;
- P1–P6 dependency order.

The following remain outside the claims of this draft:

- no implementation has started;
- no test has passed;
- no integration is complete;
- no benchmark or security validation result exists;
- no external resource is assumed safe merely because it is registered.

After explicit approval, the first implementation step is to verify Python 3.12+ and dependency compatibility, then implement the domain contracts, identity types, registration versions, canonicalization, resource-precondition model, and property/state-machine tests. Do not begin with the UI or external integrations.

**Baseline status:** This Blueprint v0.2 is frozen for P1 implementation under the approved P0 Decision Record. Any change to a frozen contract requires a new decision record or an amended, explicitly approved blueprint revision.
