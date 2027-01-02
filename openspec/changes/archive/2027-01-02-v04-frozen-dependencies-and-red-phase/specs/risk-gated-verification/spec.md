## ADDED Requirements

### Requirement: Frozen Test Dependency Drift Tracking
When `custos plan --freeze-dependencies` (or `[tool.custos].freeze_dependencies = true`) runs, `custos` SHALL record AST hashes of local helper functions and `pytest` fixtures (in the same module or ancestor `conftest.py` files) referenced by frozen `test_*` functions under `frozen_dependencies` in `acceptance.yaml` `schema_version: 2`. `custos verify` and `custos accept` SHALL verify those dependencies remain unmodified at `HEAD` or fail with exit code `1` and `plan.frozen_dependency_modified`.

#### Scenario: Modifying a frozen conftest fixture fails verification
- **WHEN** `PLAN` freezes `test_precision(reference_value)` with `--freeze-dependencies` and a later commit alters the `reference_value` fixture in `tests/conftest.py` without changing `test_precision`
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `plan.frozen_dependency_modified`

#### Scenario: Modifying a frozen local helper function fails verification
- **WHEN** `PLAN` freezes a test calling a local helper `_expected_score()` with `--freeze-dependencies` and a later commit alters `_expected_score()`
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `plan.frozen_dependency_modified`

#### Scenario: Adding an unrelated helper or fixture after PLAN succeeds
- **WHEN** a commit after `PLAN` adds a new unused helper or fixture without altering any frozen dependency
- **THEN** `custos verify` SHALL pass the frozen-dependency check

### Requirement: Optional PLAN RED-Phase Verification
When `custos plan --verify-red` runs with `--change-type` (`bugfix`, `feature`, or `refactor`), `custos` SHALL evaluate frozen tests against an isolated export of `BASE` overlaid with `PLAN` test files and classify each test as `RED`, `GREEN`, `INVALID`, or `INCONCLUSIVE`. `bugfix` and `feature` SHALL require `RED` (failing with `plan.red_phase_not_red` on `GREEN` or `plan.red_phase_invalid` on `INVALID`/`INCONCLUSIVE`), while `refactor` SHALL permit `GREEN` and `RED`.

#### Scenario: Bugfix frozen test failing on BASE passes RED-phase check
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that fails on `BASE`
- **THEN** `custos plan` SHALL exit with code `0` and record `RED` under `red_phase.results` in `acceptance.yaml`

#### Scenario: Bugfix frozen test already passing on BASE fails RED-phase check
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that already passes on `BASE`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `plan.red_phase_not_red`

#### Scenario: Refactor change permits GREEN frozen tests on BASE
- **WHEN** `custos plan --verify-red --change-type refactor` runs for a frozen test that passes on `BASE`
- **THEN** `custos plan` SHALL exit with code `0` and record `GREEN` under `red_phase.results`

#### Scenario: Skipped or broken frozen test fails RED-phase check as invalid
- **WHEN** `custos plan --verify-red --change-type bugfix` runs for a frozen test that is skipped at runtime on `BASE`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `plan.red_phase_invalid`
