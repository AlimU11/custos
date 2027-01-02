## MODIFIED Requirements

### Requirement: Frozen Test Dependency Drift Tracking
When `custos plan --freeze-dependencies` (or `[tool.custos].freeze_dependencies = true`) runs, `custos` SHALL record AST hashes of local helpers and `pytest` fixtures referenced by frozen tests under `frozen_dependencies`. `custos verify` and `custos accept` SHALL fail with `plan.frozen_dependency_modified` if a frozen dependency changes, and with `plan.frozen_dependency_rebound` if a frozen test resolves a dependency to a different definition path at `HEAD`.

#### Scenario: Modifying a frozen conftest fixture fails verification
- **WHEN** `PLAN` freezes `test_precision(reference_value)` with `--freeze-dependencies` and a later commit alters the `reference_value` fixture in `tests/conftest.py` without changing `test_precision`
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `plan.frozen_dependency_modified`

#### Scenario: Modifying a frozen local helper function fails verification
- **WHEN** `PLAN` freezes a test calling a local helper `_expected_score()` with `--freeze-dependencies` and a later commit alters `_expected_score()`
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `plan.frozen_dependency_modified`

#### Scenario: Adding an unrelated helper or fixture after PLAN succeeds
- **WHEN** a commit after `PLAN` adds a new unused helper or fixture without altering or shadowing any frozen dependency
- **THEN** `custos verify` SHALL pass the frozen-dependency check

#### Scenario: Shadowing a frozen fixture in a nested conftest.py fails verification and acceptance
- **WHEN** `PLAN` freezes `tests/unit/test_value.py::test_amount(reference)` bound to `tests/conftest.py::reference` and a later commit adds `tests/unit/conftest.py::reference`
- **THEN** `custos verify` and `custos accept` SHALL exit with code `1` and emit `plan.frozen_dependency_rebound`

### Requirement: Optional PLAN RED-Phase Verification
When `custos plan --verify-red` runs with `--change-type` (`bugfix`, `feature`, or `refactor`), `custos` SHALL evaluate frozen tests on an isolated `BASE` export overlaid with `PLAN` tests and classify each test as `RED`, `GREEN`, `INVALID`, or `INCONCLUSIVE`. Pytest setup/teardown/fixture `<error>` outcomes SHALL classify as `INVALID` (`plan.red_phase_invalid`). `bugfix` and `feature` SHALL require `RED` (`plan.red_phase_not_red` on `GREEN`), while `refactor` SHALL permit `GREEN` and `RED`.

#### Scenario: Bugfix frozen test failing on BASE passes RED-phase check
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that fails an assertion on `BASE`
- **THEN** `custos plan` SHALL exit with code `0` and record `RED` under `red_phase.results` in `acceptance.yaml`

#### Scenario: Bugfix frozen test already passing on BASE fails RED-phase check
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that already passes on `BASE`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `plan.red_phase_not_red`

#### Scenario: Refactor change permits GREEN frozen tests on BASE
- **WHEN** `custos plan --verify-red --change-type refactor` runs for a frozen test that passes on `BASE`
- **THEN** `custos plan` SHALL exit with code `0` and record `GREEN` under `red_phase.results`

#### Scenario: Skipped or broken frozen test fails RED-phase check as invalid
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that is skipped at runtime or fails pytest setup due to a missing fixture on `BASE`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `plan.red_phase_invalid`

### Requirement: Verifiable Receipt Provenance and HMAC-SHA256 Attestation
All receipt producers (`verify`, `mutate`, `dual-run`, `hygiene`) SHALL embed execution `provenance`, strip the configured attestation key env var from candidate-executing subprocesses, and sign canonical JSON with `hmac-sha256` when the key env var is set. `custos accept --require-attestation` SHALL verify signatures, emitting `accept.attestation_key_missing` (exit `2`), `accept.attestation_missing` (exit `1`), or `accept.attestation_invalid` (exit `1`).

#### Scenario: Signed receipts pass acceptance when attestation is required
- **WHEN** `CUSTOS_ATTESTATION_KEY` is set during `verify` and `custos accept --require-attestation` runs with the same key
- **THEN** `custos accept` SHALL verify the `hmac-sha256` signature, exit with code `0`, and emit `accepted: true`

#### Scenario: Tampered signed receipt fails acceptance
- **WHEN** a signed receipt is modified after signing and passed to `custos accept --require-attestation`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.attestation_invalid`

#### Scenario: Unsigned receipt fails acceptance when attestation is required
- **WHEN** a receipt without an `attestation` block is passed to `custos accept --require-attestation`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.attestation_missing`

#### Scenario: Missing attestation key environment variable exits with tool error
- **WHEN** `custos accept --require-attestation` runs while the configured attestation key environment variable is unset
- **THEN** `custos accept` SHALL exit with code `2` and report `accept.attestation_key_missing`

#### Scenario: Candidate test subprocess does not inherit attestation key
- **WHEN** `CUSTOS_ATTESTATION_KEY` is set in the parent environment while running `custos verify --write-receipt`
- **THEN** the child `pytest` process SHALL NOT see `CUSTOS_ATTESTATION_KEY` in `os.environ`, while the emitted receipt SHALL still be signed

### Requirement: Executable Profile Obligations in Change Acceptance
`custos` SHALL validate `obligations: [{id, evidence}]` against supported evidence kinds (`test`, `stand`, `mutate`, `matrix`, `examples`, `review`, `dual_run`) at `plan`, `verify`, and `accept`, rejecting unknown, empty, or conflicting duplicate entries with `profile.invalid_evidence`. `custos accept` SHALL enforce each declared obligation from Git-trusted `PLAN` `acceptance.yaml`, emitting `accept.missing_obligation` for `profile:<id> (<evidence>)` when unsatisfied.

#### Scenario: Custom profile examples obligation blocks acceptance until hygiene receipt is provided
- **WHEN** a Git-trusted `PLAN` declares a profile obligation `{id: "doc_examples", evidence: "examples"}` and `custos accept` runs without a passing `hygiene` receipt covering `examples`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` for `profile:doc_examples (examples)`

#### Scenario: Providing matching hygiene receipt satisfies custom profile examples obligation
- **WHEN** a Git-trusted `PLAN` declares `{id: "doc_examples", evidence: "examples"}` and `custos accept` receives a passing SHA-bound `hygiene` receipt with `checks.examples == "pass"`
- **THEN** `custos accept` SHALL satisfy `profile:doc_examples (examples)` and emit `accepted: true`

#### Scenario: Unknown or empty obligation evidence is rejected instead of silently ignored
- **WHEN** a profile or `PLAN` `acceptance.yaml` declares an obligation with unknown `evidence: "matrx"` or empty `evidence`
- **THEN** `custos plan`, `custos verify`, and `custos accept` SHALL fail and emit `profile.invalid_evidence`
