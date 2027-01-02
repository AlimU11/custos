# Change: Frozen Test Dependency Drift Tracking and Optional PLAN RED-Phase Verification

## Why

Two semantic gaps remain in frozen test verification:

1. **Dependency drift outside the test body**: A frozen `test_*` function body can remain AST-identical while a fixture in `conftest.py` (or the same module) or a local helper function called by the test is silently altered after `PLAN`, weakening the effective assertion without triggering `plan.frozen_test_modified`.
2. **Unverified pre-implementation failure (`RED` phase)**: Freezing a test at `PLAN` guarantees it will not be weakened during implementation, but does not verify that a new bugfix or feature test actually fails against `BASE` before implementation begins.

## What Changes

- Add `src/custos/_contracts/dependencies.py` for non-importing AST discovery and hashing of local helper functions (transitively within the test module) and `pytest` fixtures (same module and ancestor `conftest.py` files) referenced by frozen `test_*` functions.
- Add `--freeze-dependencies` to `custos plan` (and `[tool.custos].freeze_dependencies = true`), recording `frozen_dependencies` in `acceptance.yaml` `schema_version: 2` (Git-protected at `PLAN`) and failing `custos verify` / `custos accept` with `plan.frozen_dependency_modified` if any frozen dependency is deleted or modified at `HEAD`.
- Add `--verify-red` and `--change-type {feature,bugfix,refactor}` to `custos plan`, executing frozen tests against an isolated export of `BASE` overlaid with the `PLAN` test files, classifying each frozen test as `RED`, `GREEN`, `INVALID`, or `INCONCLUSIVE`, and enforcing `RED` for `bugfix`/`feature` (`plan.red_phase_not_red`, `plan.red_phase_invalid`) while allowing `GREEN` for `refactor`.

## Impact

- **Affected specs**: `risk-gated-verification`
- **Risk tier**: `R3` (adds `_contracts/dependencies.py` and extends `config.py`, `cli.py`, `_verification/planning.py`, `_verification/execution.py`, `_verification/acceptance.py`)
- **Backward compatibility**: 100% preserved; both `--freeze-dependencies` and `--verify-red` are opt-in.
