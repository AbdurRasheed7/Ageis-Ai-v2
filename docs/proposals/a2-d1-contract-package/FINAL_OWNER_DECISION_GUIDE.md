# Final Owner Decision Guide

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

The package has one canonical register: `CANONICAL_OWNER_DECISION_REGISTER.md`. It contains **27 unresolved owner decisions**, OD-01 through OD-27. This guide groups them for review; it does not choose any option.

## Decisions required for the narrow initial A2 claim

1. **OD-01–OD-02:** hard commit after durable barriers, and behavior when the registered participant is unavailable.
2. **OD-03:** one credential-revocation class and its exact credential-key trigger mapping.
3. **OD-04 and OD-06:** coordinator-only covered writes in enforcement mode, capability/facade/database controls, and explicit non-A2 treatment of unsupported writes.
4. **OD-05:** distinct fencing epoch, authority generation and barrier sequence semantics.
5. **OD-07:** finite participant registry completeness, version freeze, join/drain/removal rules and proof that every covered execution is represented.
6. **OD-08:** idempotent already-applied revocation result semantics.
7. **OD-09:** canonical key format and completeness rules.
8. **OD-15, OD-16 and OD-25–OD-26:** physical baseline remains v4, durability level, restore handling, and logical-to-physical schema lineage.
9. **OD-17–OD-18 and OD-22:** barrier release governance, resolver ownership and required audit evidence.
10. **OD-27:** disposition of A-1 as provisional/legacy compatibility or a separately governed weaker capability; A-1 is not A2/D1.

## Decisions explicitly outside the initial A2 claim

Approval-required operations are excluded from the initial A2 claim. This exclusion does **not** relax P0 approval requirements: an approval-required operation must still satisfy the frozen P0 rules and is rejected or deferred if the approved approval workflow/evidence is unavailable. The excluded approval decisions are:

- **OD-10:** approval after approver revocation;
- **OD-11:** assurance ordering;
- **OD-12:** authenticated approval workflow;
- **OD-13:** approval/action/audit transaction ownership;
- **OD-14:** approval-time evidence;
- **OD-23:** exact tenant/environment and authority-scope matching for approval.

Other explicit initial exclusions are:

- **OD-19:** status-read policy after credential revocation;
- **OD-20:** delegated real-resource scope encoding;
- **OD-21:** legacy in-flight rows, which remain non-claimable;
- **OD-24:** multi-resource transitions;
- any authority class, participant or write path not included by OD-03, OD-04 and OD-07.

## Decisions for broader future A2 architecture

The broader architecture may later expand authority classes, participants, approval operations, delegation, multi-resource transitions, restore handling and durability. Each expansion requires the applicable canonical OD decision, registry/version update, acceptance evidence and a new owner authorization. The broad architecture is not claimed by the initial scope.

## Owner decision checklist

- [ ] Decide the applicable OD-01–OD-09 and OD-15–OD-18/OD-22/OD-25–OD-26 questions for the initial scope.
- [ ] Record the A-1 disposition under OD-27 without treating it as A2 approval.
- [ ] Record explicit exclusions for OD-10–OD-14, OD-19–OD-21, OD-23 and OD-24.
- [ ] Keep current physical schema baseline at v4 unless a later owner-approved record establishes another baseline.
- [ ] Approve neither A-1 nor A2/D1 implicitly by accepting this guide.
- [ ] Issue separate implementation authorization only after contract reconciliation and independent review.
