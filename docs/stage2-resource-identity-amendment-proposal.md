# Proposed Resource-Identity Contract Amendment

**Status: PENDING APPROVAL**

This proposal does not change runtime behavior and does not add adapters.

The frozen blueprint requires adapter-defined canonical resource identity rules,
NFC normalization for textual fields, and rejection or resolution of ambiguous
aliases. It deliberately forbids assuming generic URL/path normalization.

The smallest explicit amendment is:

1. Generic resource identity values reject Unicode control and other non-printing
   separator characters.
2. Percent signs and percent-encoded values remain opaque in the generic layer;
   generic URL decoding is forbidden.
3. Each adapter must declare whether encoded separators are valid opaque data,
   equivalent to decoded separators, or rejected.
4. Adapter-specific alias, redirect, case, confusable, symlink, and decoded-path
   rules must resolve to one canonical identity before authorization/fingerprinting
   or reject the request as ambiguous.
5. The resolved identity returned at execution must be compared with the
   authorized identity where the adapter contract requires it.

This preserves case and opaque percent forms in the generic identity model while
preventing an adapter from silently treating aliases as the same resource.
Approval is required before control-character rejection or any adapter-specific
normalization is implemented.
