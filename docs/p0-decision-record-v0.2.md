# AegisAI v2 P0 Decision Record
## Decision Record for Blueprint v0.2

**Status:** Approved and frozen implementation baseline  
**Date:** 2026-10-24  
**Scope:** Section 19.1 proposed defaults and Section 19.2 explicit decisions in `engineering-blueprint-v0.2-revised-draft.md`  
**Approval:** Explicitly approved by the user on 2026-10-24, including PD-01 through PD-12 and D-01 through D-09.  
**Implementation status:** P1 implementation is authorized within this frozen scope.  
**Boundary:** API keys are approved for initial development only, not as a production authentication guarantee. No real external integrations or Control Center implementation are authorized in P1.

## 1. Scope note

Section 19.1 of the current v0.2 document contains **12** proposed defaults, although the request refers to nine. This record covers all 12 so that no existing default is silently omitted. Section 19.2 contains the stated nine explicit decisions.

The values below were proposed for approval and are now the frozen implementation baseline for the affected phases.

## 2. Proposed defaults from Section 19.1

| ID | Proposed freeze value | Rationale | Affected phases |
|---|---|---|---|
| PD-01 | Initial adapters must be idempotent or reliably reconcilable. Defer ambiguous non-idempotent operations. | Prevents unsafe duplicate side effects while crash recovery is being established. | P1, P2, P3 |
| PD-02 | State-mutating mock adapters use versioned compare-and-set. | Provides a concrete defense against resource-state TOCTOU races. | P1, P2, P6 |
| PD-03 | Self-approval is prohibited by default. | Prevents an agent, task owner, proposer, or execution worker from satisfying its own human-approval requirement. | P1, P2, P4 |
| PD-04 | Human-required approval requires a `HUMAN` principal and configured authentication assurance. | Separates human authority from agent and service credentials. | P1, P2, P4 |
| PD-05 | Security-relevant changes to policy, registration, credential authority, delegation, approval authority, or resource preconditions invalidate pending approvals. | Conservative and testable stale-approval behavior. | P1, P2, P5, P6 |
| PD-06 | SQLite-first audit claims are limited to internal tamper evidence, not protection against a privileged database attacker. | Avoids overstating guarantees before external anchoring exists. | P2, P3, P6 |
| PD-07 | Sandbox decision TTL starts at five minutes, bounded by the operation security profile. | Provides a concrete initial freshness value without making it universal. | P1, P2 |
| PD-08 | One decision authorizes one execution attempt. Repeated requests with the same execution idempotency key return that attempt. | Separates HTTP retry from a new side-effecting attempt. | P1, P2 |
| PD-09 | A new retry requires an explicit safe-retry capability or fresh authorization. | Prevents accidental duplicate invocation after failure or uncertainty. | P1, P2, P6 |
| PD-10 | Preserve `OUTCOME_UNKNOWN` until reconciliation or governed manual resolution establishes the outcome. | Prevents timeout/crash ambiguity from being mislabeled as failure or success. | P1, P2, P6 |
| PD-11 | The Control Center consumes service APIs only and never bypasses the gateway or persistence boundary. | Keeps the UI out of the security boundary and prevents fake/live metric divergence. | P4, P6 |
| PD-12 | API keys plus a pluggable principal resolver are sufficient for initial development; stronger standalone authentication can be added behind the same port. | Keeps P1 implementable without fixing the enterprise deployment mechanism prematurely. | P1, P2; standalone hardening later |

## 3. Explicit decisions from Section 19.2

| ID | Recommended chosen value | Genuine trade-off/conflict | Affected phases |
|---|---|---|---|
| D-01 Initial standalone authentication | **Choose API keys only for initial standalone development; preserve the resolver interface for later OIDC/JWT.** | OIDC/JWT improves enterprise identity but adds issuer, key rotation, and deployment complexity before core semantics are tested. | P1, P2; standalone hardening |
| D-02 Approval authority model | **Use one eligible human approver for the initial workflow; represent authority as a policy-controlled role so dual control can be added without redesign.** | Dual control is stronger for sensitive operations but adds workflow and research complexity. | P1, P2, P4; dual control later |
| D-03 Self-approval scope | **Universally prohibit self-approval for the initial system.** | Limited administrative exceptions may be useful operationally, but they create a high-risk bypass and should require a future explicit governance policy. | P1, P2, P5 |
| D-04 Audit durability mode | **Production-like and research runs block/defer when mandatory durable evidence is unavailable. A clearly labeled development-only degraded mode may exist later, but is not part of the trusted baseline.** | A degraded mode improves local development availability but weakens evidence claims and can contaminate experiments. | P1, P2, P3, P6 |
| D-05 Policy-change behavior | **Every security-relevant policy, permission, registration, authority, delegation, or resource-precondition change invalidates pending approvals and requires fresh evaluation.** | Preserving approvals would reduce operational friction but increases stale-authorization risk. | P1, P2, P5, P6 |
| D-06 Initial adapter class | **Idempotent or reliably reconcilable mock operations only. Defer ambiguous non-idempotent operations.** | Non-idempotent operations would broaden research realism but cannot safely support automatic recovery without stronger resource contracts. | P1, P2, P3 |
| D-07 Resource-state model | **Versioned compare-and-set is mandatory for state-mutating mock adapters.** | A weaker identity-only model is simpler but cannot defend state-sensitive TOCTOU races. | P1, P2, P6 |
| D-08 Research protocol | **Freeze protocol before reportable runs: paired/blocked comparisons where possible, frozen model/tool/policy/software settings, separate tuning and evaluation scenarios, trace-derived metrics, and predeclared repetitions/statistics. Exact numbers remain a research-plan subdecision.** | Human approvals may improve realism but add variability; simulated approvals improve repeatability. | P3, P6 |
| D-09 External audit anchoring | **For v0.2, claim only internal tamper evidence. Do not require external signed checkpoints for P2 baseline, but do not call SQLite-only audit production-grade against privileged database attackers.** | External anchoring strengthens governance but introduces infrastructure and operational scope beyond the initial platform core. | P2, P3, P5; stronger governance later |

## 4. Genuine conflicts and resolution

No conflict requires changing the established AegisAI architecture. The meaningful trade-offs are resolved as follows:

1. **Availability versus evidence:** production-like and research execution blocks on mandatory audit persistence; degraded execution is not part of the trusted baseline.
2. **Recovery breadth versus safety:** initial adapters are restricted to idempotent or reliably reconcilable operations; ambiguous non-idempotent operations are deferred.
3. **Enterprise authentication versus P1 feasibility:** API keys are used behind a replaceable resolver initially; OIDC/JWT remains a later deployment choice.
4. **Approval strength versus workflow simplicity:** one eligible human approver is sufficient initially, with role-based authority preserved for future dual control.
5. **Operational convenience versus stale authorization risk:** security-relevant changes invalidate pending approvals by default.
6. **Audit integrity versus infrastructure scope:** v0.2 claims internal tamper evidence only; external anchoring is a future strengthening, not an implied current guarantee.
7. **Research realism versus reproducibility:** initial research favors deterministic/reconcilable adapters and frozen, trace-derived comparisons; human approval variability is an explicit later research choice.

## 5. Freeze conditions after approval

After explicit approval, the following become frozen P1/P2 contracts:

- principal and credential types;
- approval eligibility and self-approval prohibition;
- registration-version and policy-version invalidation behavior;
- action/resource fingerprint inputs;
- compare-and-set resource preconditions;
- execution-attempt idempotency and retry rules;
- `OUTCOME_UNKNOWN` handling;
- mandatory audit behavior;
- initial adapter capability scope;
- P3 experiment-control requirements.

Any later change to these contracts requires a new decision record or an amended, explicitly approved blueprint revision.

## 6. Approval record

The user explicitly approved:

1. PD-01 through PD-12; and
2. D-01 through D-09.

The approved baseline preserves the modular-monolith architecture, trusted Action Gateway, deterministic security enforcement, SDK/service boundary, SQLite-first direction, and P0–P6 roadmap in Blueprint v0.2. Changes to these frozen contracts require a new decision record or an amended, explicitly approved blueprint revision.
