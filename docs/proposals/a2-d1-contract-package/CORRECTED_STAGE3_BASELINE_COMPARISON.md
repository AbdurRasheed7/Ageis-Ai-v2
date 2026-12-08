# Corrected Stage 3 Baseline Comparison

**Status: PROPOSED — NOT APPROVED FOR IMPLEMENTATION**

## Compared artifacts

| Label | Artifact | Role | Result |
|---|---|---|---|
| Original candidate | Archived pristine source `d769c6ef32b749360a072441bc786225819f47d6dcd521bd5a45bf7c70a1819a` | Historical candidate baseline | 182-test baseline reported in Claude material |
| Corrected candidate | `omnirush_ai_corrected.zip` | Claude’s corrected Stage 3 candidate | Independently reproduced 236 tests |
| Current workspace | `C:\Users\ABDUR RASHEED\omnirush.ai` | Live assessment target | Hash-identical to the original candidate for the compared implementation/test files; contains the owner proposal package |

The second supplied archive `omnirush.ai (2).zip` contains a broad workspace/snapshot tree plus embedded handover material. Its clean `omnirush.ai/src`, `tests`, `docs` and project metadata were inspected as a snapshot source; it is not treated as the live workspace.

## File-level implementation comparison

Against the original candidate, the corrected candidate has:

- **9 added relevant files:** 2 source modules, 1 test module, 4 correction reports, 1 boundary statement and 1 A-1 proposal.
- **7 modified implementation/test files:** `gateway.py`, `document_store.py`, `sqlite.py`, `ports.py`, `test_evaluation.py`, `test_execution_gateway.py`, `test_policies.py`.
- **5 removed metadata-only files:** generated `src/aegisai.egg-info` files.
- **No removed application source or original test files.**

### Added files

| File | SHA-256 |
|---|---|
| `src/aegisai/domain/authority_keys.py` | `388438f794671b1ea064c7f3e50e0cffcfa896a835258ddf7b05139e7f37441d` |
| `src/aegisai/enforcement/revocation.py` | `998809a8e60f8c051a34db649aef8f2d65b42817d9ba6a8a1e010828e596b3e2` |
| `tests/test_stage3_corrections.py` | `bc76895d20d2c1b79cd3871d23c6ad68aca55ffb028eff1ea2c7efbbc6f0f729` |

The added documentation hashes are recorded in the corrected archive’s own file inventory and are not treated as implementation evidence.

### Modified source/test hashes

| File | Original candidate | Corrected candidate | Current workspace |
|---|---|---|---|
| `src/aegisai/enforcement/gateway.py` | `3a3ce4e5…faf74a4` | `ee479c54…0cbb1b1` | `3a3ce4e5…faf74a4` |
| `src/aegisai/enforcement/document_store.py` | `b9b494ed…b0101908` | `94613fc0…a6f10ea` | `b9b494ed…b0101908` |
| `src/aegisai/storage/sqlite.py` | `0e61b50e…beb0725` | `8539c0df…315defb` | `0e61b50e…beb0725` |
| `src/aegisai/storage/ports.py` | `c4a87416…9ccbc88` | `668a3422…c0d7d91` | `c4a87416…9ccbc88` |
| `tests/test_execution_gateway.py` | `d3ecd7b9…b9f813` | `9f9e9cea…71db83` | `d3ecd7b9…b9f813` |
| `tests/test_evaluation.py` | `a864907e…e272fe` | `9b9485f0…c76a72` | `a864907e…e272fe` |
| `tests/test_policies.py` | `bcb8c09c…17802c` | `23cc0b52…566892` | `bcb8c09c…17802c` |

Ellipses are display-only; full hashes are available from the source archives and can be regenerated from the extracted trees.

## Schema and migration differences

- Original/current workspace: `SCHEMA_VERSION = 4`.
- Corrected candidate: `SCHEMA_VERSION = 5`.
- Corrected migration 5 adds `authority_revocation_outbox` with pending/published state and publish-attempt count.
- Corrected resource storage adds authority generations/publications and fence authority-key binding through additive resource initialization.
- Corrected migration changes existing test schema pins from 4 to 5.

The corrected v5 migration is a candidate-specific implementation fact, not an owner-approved migration baseline. It must not be merged into the live workspace without a migration-lineage decision.

## API/interface differences

The corrected candidate adds or changes internal interfaces:

- `MockDocumentStore.register_fence(..., authority_keys=...)`.
- `MockDocumentStore.read_authority_generations(...)`.
- `MockDocumentStore.publish_revocation(...)`.
- `MockDocumentStore.lease_view(...)`.
- `MockDocumentStore.apply_update(..., authority_generations=...)`.
- `RevocationPublisher.publish_pending()`.
- Gateway constructor support for an optional `RevocationPublisher`.
- Execution attempts carry authority-key bindings and resource generation evidence.

These are not public API/SDK approvals and do not authorize integration.

## Test differences

- Corrected candidate adds `tests/test_stage3_corrections.py`, reported as 54 tests.
- Seven existing tests are modified; Claude reports no removals or weakening.
- The modifications include schema-version assertions and advancing the resource clock in recovery tests so live-lease recovery is refused.
- Current workspace retains the original candidate test hashes and does not contain the 54 added correction tests.

## Candidate status

Claude’s corrected archive is a credible **provisional candidate baseline**, independently reproducible at 236 tests. It is not the live workspace, not an approved Stage 3 contract, and not an A2/D1 implementation.
