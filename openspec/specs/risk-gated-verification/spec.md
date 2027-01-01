# risk-gated-verification Specification

## Purpose

Enforce path-floor risk tiers (`R0`–`R4`), append-only frozen contract tests (`R2+`), SHA-bound independent review verdicts (`R3+`), clean Git checkouts, and isolated OpenSpec roots.

## Requirements

### Requirement: Path-Floor Risk Tier Resolution
The CLI SHALL compute the minimum risk tier (`R0`, `R1`, `R2`, `R3`, or `R4`) for a clean Git range `BASE..HEAD` from `[tool.custos.risk_floor]` glob patterns in `pyproject.toml`, allowing explicit escalation and rejecting any downgrade below the computed floor.

#### Scenario: Escalation above path floor is accepted
- **WHEN** changed files match only `R1` path rules and the change declares risk tier `R2`
- **THEN** `custos tier` and `custos verify` SHALL accept the effective tier `R2` and enforce all `R2` gates

#### Scenario: Downgrade below path floor is rejected
- **WHEN** any changed file matches an `R3` path rule and the change declares risk tier `R1` or `R2`
- **THEN** verification SHALL exit with code `1` and emit error code `risk.downgrade_forbidden`

### Requirement: Append-Only Frozen Contract Tests
For changes at effective tier `R2` or higher, `custos plan` SHALL record the `PLAN` commit SHA and AST inventory of frozen `test_*` functions, and `custos verify` SHALL permit adding new `test_*` functions after `PLAN` while rejecting deletion or modification of any frozen `test_*` function.

#### Scenario: Adding a new counterexample test after PLAN succeeds
- **WHEN** a commit between `PLAN` and `HEAD` adds a new `test_*` function to a frozen test file without altering existing frozen `test_*` functions
- **THEN** `custos verify` SHALL pass the frozen-test check without requiring a new `PLAN`

#### Scenario: Weakening or deleting a frozen test fails verification
- **WHEN** a commit between `PLAN` and `HEAD` deletes or modifies the AST body of a frozen `test_*` function or adds `skip`/`xfail` to it
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `plan.frozen_test_modified`

#### Scenario: Tampered acceptance.yaml or broken BASE-PLAN-HEAD ancestry is rejected
- **WHEN** `acceptance.yaml` does not match the Git objects at `PLAN`, or `BASE -> PLAN -> HEAD` Git ancestry does not hold
- **THEN** `custos verify` and `custos archive-check` SHALL reconstruct frozen tests from Git objects at `PLAN`, exit with code `1`, and emit `plan.acceptance_tampered` or `plan.invalid_ancestry`

#### Scenario: Empty frozen test plan at R2+ requires explicit justification
- **WHEN** `custos plan` or `custos verify` runs at tier `R2+` with zero frozen `test_*` functions and no explicit `--allow-empty-reason`
- **THEN** the command SHALL exit with code `1` and emit error code `plan.empty_frozen_tests`

#### Scenario: Runtime skipped or uncollected frozen pytest tests fail verification
- **WHEN** `custos verify` runs with `runner = "pytest"` at tier `R2+` and a frozen `test_*` is skipped or deselected at runtime
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `tests.frozen_not_executed`

### Requirement: SHA-Bound Independent Review Verdict for R3+
For changes at effective tier `R3` or higher, `custos verify` SHALL require a structured review verdict file whose `base_sha`, `reviewed_sha`, and `verdict` match the exact verified `BASE`, `HEAD`, and `"pass"`.

#### Scenario: Stale review SHA is rejected
- **WHEN** `custos verify` runs at tier `R3` with a `review.json` whose `reviewed_sha` does not match `HEAD`
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `review.sha_mismatch`

### Requirement: Clean Checkout and OpenSpec Root Isolation
All revision-bound commands (`tier`, `plan`, `verify`, `archive-check`, `evidence`) SHALL require a clean Git working tree and `custos doctor` SHALL reject an OpenSpec root resolved outside the active Git checkout.

#### Scenario: Dirty working tree fails fast
- **WHEN** `custos verify` or `custos evidence` is invoked with uncommitted modifications in the checkout
- **THEN** the command SHALL exit with code `2` and emit error code `git.dirty_checkout`

### Requirement: Project Interpreter Resolution and Stand Stage Commands
`custos verify` SHALL resolve the Python interpreter used to execute project tests from `--runner-python`, `[tool.custos].runner_python`, an auto-detected project `.venv`, or `sys.executable` (in that order), and SHALL support `--stage local`, `--stage stand`, and `--stage all` so local tests and `[tool.custos].stand_commands` can run independently without duplication or together in a single pass.

#### Scenario: Global CLI uses project virtual environment interpreter
- **WHEN** `custos verify` runs from a globally installed CLI in a repository with a configured `runner_python` or local `.venv`
- **THEN** the configured test runner SHALL execute under that project interpreter without dereferencing POSIX virtualenv symlinks

#### Scenario: Configured stand commands run under verify --stage stand
- **WHEN** `[tool.custos].stand_commands` is configured and `custos verify --stage stand` executes
- **THEN** `custos verify` SHALL run shared checks and `stand_commands` with `{python}` expanded to the resolved interpreter without re-running the local test suite, failing with exit code `1` and `stand.command_failed` if any command exits non-zero

#### Scenario: Combined all stage runs shared checks once and reports local and stand separately
- **WHEN** `custos verify --stage all` executes with `[tool.custos].stand_commands` configured
- **THEN** shared checks (`evidence`, frozen tests, `review`) SHALL execute once, local tests and stand commands SHALL both execute with separate status entries under `checks.local` and `checks.stand`, and `remaining_obligations` for `R3` SHALL exclude `stage:stand`

### Requirement: SHA-Bound Stage Receipts and Unified Change Acceptance
`custos verify`, `custos mutate`, and `custos dual-run` SHALL write compact SHA-bound JSON receipts via `--write-receipt PATH`. `custos accept` SHALL require exact `base_sha` and `head_sha` matching on `verify` and `dual_run` receipts (rejecting missing `base_sha`), verify `base_sha` on `mutate` receipts when present, and confirm all tier obligations pass before emitting `accepted: true`.

#### Scenario: R3 change acceptance succeeds when all SHA-bound receipts match HEAD
- **WHEN** `custos accept` runs at effective tier `R3` with passing SHA-bound receipts for `stage:local`, `stage:stand`, `mutate`, and an independent `review.json` matching `BASE` and `HEAD`
- **THEN** `custos accept` SHALL exit with code `0` and emit `accepted: true` with `missing_obligations: []`

#### Scenario: Missing or stale stage receipt blocks R3 acceptance
- **WHEN** `custos accept` runs at effective tier `R3` without a `mutate` receipt or with a receipt whose `head_sha` or `base_sha` does not match `BASE..HEAD` (including a `verify` or `dual_run` receipt missing `base_sha`)
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` or `accept.receipt_sha_mismatch`

### Requirement: OpenSpec Delta Scenario Preservation in Archive Check
`custos archive-check` SHALL inspect delta specification files (`specs/**/spec.md`) in the archived change and verify that every `#### Scenario:` declared under `## ADDED Requirements` or `## MODIFIED Requirements` is present in the corresponding main specification under `openspec/specs/`.

#### Scenario: Lost scenario during OpenSpec archive sync fails archive-check
- **WHEN** an archived change declares `#### Scenario: X` under `## ADDED Requirements` in `specs/example/spec.md` and `openspec/specs/example/spec.md` omits `#### Scenario: X`
- **THEN** `custos archive-check` SHALL exit with code `1` and emit error code `archive.scenario_lost`

### Requirement: Native Dual-Run Comparison and R4 Receipt Production
`custos dual-run` SHALL execute a trusted `custos` command and a candidate `custos` command against the same clean Git revision and control scenarios, compare their exit codes and error codes, allow explicitly justified differences via `--allow-diff`, and optionally emit a SHA-bound `kind: "dual_run"` receipt via `--write-receipt`.

#### Scenario: Matching trusted and candidate outcomes pass and write a dual_run receipt
- **WHEN** `custos dual-run` executes both trusted and candidate commands on a clean repository for a control scenario and both produce identical exit codes and error codes
- **THEN** `custos dual-run` SHALL exit with code `0`, report `match: true` for the scenario, and write a valid SHA-bound `kind: "dual_run"` receipt consumable by `custos accept` at tier `R4`

#### Scenario: Unexpected behavioral divergence fails dual-run
- **WHEN** the trusted and candidate commands produce different exit codes or error codes and the difference is not declared in `--allow-diff`
- **THEN** `custos dual-run` SHALL exit with code `1` and emit error code `dual_run.unexpected_diff`

#### Scenario: Explicitly justified bug-fix divergence passes dual-run
- **WHEN** the candidate command rejects a scenario that the trusted command accepted and the exact difference is justified via `--allow-diff`
- **THEN** `custos dual-run` SHALL exit with code `0`, record the justification under `allowed_diff_reason`, and emit a passing `kind: "dual_run"` receipt

### Requirement: Resilient Editable CLI Provenance Reporting
`custos doctor` SHALL determine editable CLI `git_sha` and `dirty` provenance fields independently so that a failure inspecting working-tree status does not discard a successfully resolved `git_sha`.

#### Scenario: Working-tree status failure preserves editable git_sha
- **WHEN** `custos doctor` runs from an editable installation where `git rev-parse --short=12 HEAD` succeeds and `git status --porcelain` fails
- **THEN** `custos doctor` SHALL populate `data.custos.git_sha` with the resolved short SHA and set `data.custos.dirty` to `null`

### Requirement: Append-Only Frozen Parameterized Pytest Instances
For `acceptance.yaml` `schema_version: 2`, `custos plan --freeze-instances` (or `[tool.custos].freeze_instances = true`) SHALL collect concrete `pytest` nodeids via the project interpreter and record them in `frozen_instances`. `custos verify` SHALL reconstruct `frozen_instances` from Git at `PLAN`, allow adding new instances, and fail with exit code `1` and `tests.frozen_instance_not_executed` if any frozen instance is deselected, skipped, or fails.

#### Scenario: Deselecting a single parameterized instance fails verification
- **WHEN** `PLAN` freezes `tests/test_matrix.py::test_adapter[pg]` and `tests/test_matrix.py::test_adapter[ch]` under `frozen_instances` and `custos verify` runs with `test_adapter[ch]` deselected (e.g. via `PYTEST_ADDOPTS=-k "not test_adapter[ch]"`)
- **THEN** `custos verify` SHALL exit with code `1` and emit error code `tests.frozen_instance_not_executed` with `outcome: "not_collected"` for `tests/test_matrix.py::test_adapter[ch]`

#### Scenario: Adding a new parameterized instance after PLAN succeeds
- **WHEN** `PLAN` freezes `tests/test_matrix.py::test_adapter[pg]` and `tests/test_matrix.py::test_adapter[ch]` and `HEAD` adds `test_adapter[duckdb]` while keeping both frozen instances passing
- **THEN** `custos verify` SHALL pass the frozen-instance check

#### Scenario: Dynamic pytest_generate_tests instances are frozen and verified
- **WHEN** a test suite generates parameterized instances dynamically via `pytest_generate_tests` and `custos plan --freeze-instances` records them
- **THEN** `custos verify` SHALL require every frozen dynamic instance to execute and pass

### Requirement: Unified Obligation Traceability and Seven-State Applicability Matrix
For `acceptance.yaml` `schema_version: 2` declaring `requirements`, `custos plan` and `custos verify` SHALL expand `Requirement -> Scenario -> Applicability` rules into obligations classified into `PASSED`, `FAILED`, `SKIPPED`, `NOT_COLLECTED`, `ENV_ERROR`, `UNSUPPORTED`, or `NOT_APPLICABLE`. `SKIPPED` and `NOT_COLLECTED` SHALL NEVER pass as explicit exclusions, and `custos archive-check` SHALL verify traced targets remain in `openspec/specs/`.

#### Scenario: Unmapped OpenSpec delta scenario fails traceability check
- **WHEN** an active OpenSpec change declares a scenario in its delta spec and `acceptance.yaml` `schema_version: 2` includes `requirements` without mapping that scenario (and without an explicit `not_applicable` exclusion)
- **THEN** `custos plan` and `custos verify` SHALL exit with code `1` and emit error code `traceability.unmapped_scenario`

#### Scenario: Explicitly excluded unsupported matrix cell passes while skipped active cell fails
- **WHEN** a scenario applies to `backend: [postgres, clickhouse]` with `{backend: duckdb}` explicitly excluded as `unsupported` with a reason, and both `postgres` and `clickhouse` tests pass
- **THEN** `custos verify` SHALL classify `duckdb` as `UNSUPPORTED` and pass, whereas a runtime `SKIPPED` or `NOT_COLLECTED` result for `clickhouse` SHALL fail with `obligation.unsatisfied`

#### Scenario: Archived traceability target missing from main specs fails archive-check
- **WHEN** `acceptance.yaml` `schema_version: 2` binds a requirement scenario and `custos archive-check` finds that target missing from `openspec/specs/`
- **THEN** `custos archive-check` SHALL exit with code `1` and emit error code `archive.traceability_broken`

### Requirement: Consumer-Defined Acceptance Profiles with Monotonic Inheritance
`custos plan --profile NAME` SHALL resolve `NAME` against built-in profiles and project-local YAML profiles in `[tool.custos].profiles_dir` (default `.custos/profiles/`). A profile declaring `extends` SHALL inherit all parent checks/obligations and compute `effective_default_tier = max_tier(parent, child)`. Inheritance cycles SHALL fail with `profile.cycle_detected`, and lowering `default_tier` or removing parent checks/obligations SHALL fail with `profile.downgrade_forbidden`.

#### Scenario: Custom profile extends built-in profile monotonically
- **WHEN** `.custos/profiles/metric.yaml` declares `extends: pure`, `default_tier: R3`, and adds custom obligations
- **THEN** `custos plan <change> --base BASE --profile metric` SHALL succeed, inherit all `pure` checks plus the new obligations, and apply effective tier `R3`

#### Scenario: Inheritance cycle is rejected
- **WHEN** profile `a` extends `b` and profile `b` extends `a`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `profile.cycle_detected`

#### Scenario: Downgrading parent tier or dropping parent obligations is rejected
- **WHEN** a child profile extending `storage` (`default_tier: R3`) declares `default_tier: R1` or specifies `drop_obligations` / `remove_checks`
- **THEN** `custos plan` SHALL exit with code `1` and emit error code `profile.downgrade_forbidden`
