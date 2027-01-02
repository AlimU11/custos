# risk-gated-verification Specification

## Purpose

Enforce path-floor risk tiers (`R0`–`R4`), append-only frozen contract tests (`R2+`), SHA-bound independent review verdicts (`R3+`), clean Git checkouts, and isolated OpenSpec roots.

## Requirements

### Requirement: Path-Floor Risk Tier Resolution
The CLI SHALL compute the minimum risk tier (`R0`–`R4`) for a clean Git range `BASE..HEAD` from `[tool.custos.risk_floor]` glob patterns, any Git-trusted frozen `PLAN` `risk_tier`, and any profile `minimum_tier`. Escalation above the floor SHALL be allowed, downgrading below the path floor SHALL emit `risk.downgrade_forbidden`, and downgrading below a frozen `PLAN` tier (via `--tier` or working-tree `acceptance.yaml`) SHALL emit `risk.frozen_tier_downgrade`.

#### Scenario: Escalation above path floor is accepted
- **WHEN** changed files match only `R1` path rules and the change declares risk tier `R2`
- **THEN** `custos tier` and `custos verify` SHALL accept the effective tier `R2` and enforce all `R2` gates

#### Scenario: Downgrade below path floor is rejected
- **WHEN** any changed file matches an `R3` path rule and the change declares risk tier `R1` or `R2`
- **THEN** verification SHALL exit with code `1` and emit error code `risk.downgrade_forbidden`

#### Scenario: Downgrade below frozen PLAN tier is rejected
- **WHEN** a Git-trusted `PLAN` freezes `risk_tier: R3` (or `R2`) and `custos verify` or `custos accept` is invoked with `--tier R2` or with working-tree `acceptance.yaml` lowered to `R1`
- **THEN** the command SHALL exit with code `1` and emit error code `risk.frozen_tier_downgrade`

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
`custos verify`, `custos mutate`, and `custos dual-run` SHALL write compact SHA-bound JSON receipts via `--write-receipt PATH`. `custos accept` SHALL require exact `base_sha` and `head_sha` matching on `verify` and `dual_run` receipts, reject `verify` receipts whose `effective_tier` is below the resolved acceptance tier (`accept.receipt_tier_insufficient`), verify `base_sha` on `mutate` receipts when present, and confirm all tier obligations pass before emitting `accepted: true`.

#### Scenario: R3 change acceptance succeeds when all SHA-bound receipts match HEAD
- **WHEN** `custos accept` runs at effective tier `R3` with passing SHA-bound receipts for `stage:local`, `stage:stand`, `mutate`, and an independent `review.json` matching `BASE` and `HEAD`
- **THEN** `custos accept` SHALL exit with code `0` and emit `accepted: true` with `missing_obligations: []`

#### Scenario: Missing or stale stage receipt blocks R3 acceptance
- **WHEN** `custos accept` runs at effective tier `R3` without a `mutate` receipt or with a receipt whose `head_sha` or `base_sha` does not match `BASE..HEAD` (including a `verify` or `dual_run` receipt missing `base_sha`)
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` or `accept.receipt_sha_mismatch`

#### Scenario: Lower-tier verify receipt is rejected for higher-tier acceptance
- **WHEN** `custos accept` runs at effective tier `R3` with a `verify` receipt recorded at `effective_tier: "R2"`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.receipt_tier_insufficient`

### Requirement: OpenSpec Delta Scenario Preservation in Archive Check
`custos archive-check` SHALL inspect delta specification files (`specs/**/spec.md`) in the archived change and verify that every `#### Scenario:` declared under `## ADDED Requirements` or `## MODIFIED Requirements` is present in the corresponding main specification under `openspec/specs/`.

#### Scenario: Lost scenario during OpenSpec archive sync fails archive-check
- **WHEN** an archived change declares `#### Scenario: X` under `## ADDED Requirements` in `specs/example/spec.md` and `openspec/specs/example/spec.md` omits `#### Scenario: X`
- **THEN** `custos archive-check` SHALL exit with code `1` and emit error code `archive.scenario_lost`

### Requirement: Native Dual-Run Comparison and R4 Receipt Production
`custos dual-run` SHALL compare trusted and candidate `custos` CLIs on control scenarios identified as `scenario-<index>`, support `--allow-diff "<error_code_or_scenario>:<reason>"`, and optionally write a SHA-bound `kind: "dual_run"` receipt via `--write-receipt`.

#### Scenario: Matching trusted and candidate outcomes pass and write a dual_run receipt
- **WHEN** trusted and candidate commands produce identical exit codes and error codes
- **THEN** `custos dual-run` SHALL exit with code `0`, report `match: true`, and write a `kind: "dual_run"` receipt

#### Scenario: Unexpected behavioral divergence fails dual-run
- **WHEN** trusted and candidate outcomes differ without a matching `--allow-diff`
- **THEN** `custos dual-run` SHALL exit with code `1` and emit `dual_run.unexpected_diff`

#### Scenario: Explicitly justified bug-fix divergence passes dual-run
- **WHEN** the candidate command rejects a scenario that the trusted command accepted and the exact difference is justified via `--allow-diff` using error code or `scenario-<index>`
- **THEN** `custos dual-run` SHALL exit with code `0`, record `allowed_diff_reason`, and emit a passing `kind: "dual_run"` receipt

### Requirement: Resilient Editable CLI Provenance Reporting
`custos doctor` SHALL determine editable CLI `git_sha` and `dirty` provenance fields independently so that a failure inspecting working-tree status does not discard a successfully resolved `git_sha`.

#### Scenario: Working-tree status failure preserves editable git_sha
- **WHEN** `custos doctor` runs from an editable installation where `git rev-parse --short=12 HEAD` succeeds and `git status --porcelain` fails
- **THEN** `custos doctor` SHALL populate `data.custos.git_sha` with the resolved short SHA and set `data.custos.dirty` to `null`

### Requirement: Append-Only Frozen Parameterized Pytest Instances
For `acceptance.yaml` `schema_version: 2`, `custos plan --freeze-instances` SHALL record `expectations_sha` and concrete `pytest` nodeids. When `--frozen PLAN` references a commit containing `acceptance.yaml` (`BASE <= expectations_sha <= PLAN <= HEAD`), `verify` and `accept` SHALL reconstruct protected plan fields from Git at `PLAN` (`plan.acceptance_tampered` on drift). Append-only literal `@pytest.mark.parametrize` additions preserving prior values and function body SHALL pass.

#### Scenario: Deselecting a single parameterized instance fails verification
- **WHEN** `PLAN` freezes `tests/test_matrix.py::test_adapter[pg]` and `tests/test_matrix.py::test_adapter[ch]` under `frozen_instances` and `custos verify` runs with `test_adapter[ch]` deselected
- **THEN** `custos verify` SHALL exit with code `1` and emit `tests.frozen_instance_not_executed` with `outcome: "not_collected"`

#### Scenario: Tampering with frozen_instances or applicability matrix after PLAN fails verification
- **WHEN** a commit after the frozen `PLAN` commit removes an entry from `frozen_instances` or moves an active matrix coordinate into `excluded` in `acceptance.yaml`
- **THEN** `custos verify --frozen PLAN` SHALL reconstruct the trusted plan from Git at `PLAN`, exit with code `1`, and emit `plan.acceptance_tampered`

#### Scenario: Adding a new parameterized instance after PLAN succeeds
- **WHEN** `HEAD` appends a new literal parameter to `@pytest.mark.parametrize` (preserving all prior values and function body) or appends a dynamic parameter via `pytest_generate_tests`
- **THEN** `custos verify` SHALL pass both the frozen-test and frozen-instance checks

#### Scenario: Dynamic pytest_generate_tests instances are frozen and verified
- **WHEN** a test suite generates parameterized instances dynamically via `pytest_generate_tests` and `custos plan --freeze-instances` records them
- **THEN** `custos verify` SHALL require every frozen dynamic instance to execute and pass

### Requirement: Unified Obligation Traceability and Seven-State Applicability Matrix
For `acceptance.yaml` `schema_version: 2` declaring `requirements`, `custos plan` and `custos verify` SHALL expand obligations into `PASSED`, `FAILED`, `SKIPPED`, `NOT_COLLECTED`, `ENV_ERROR`, `UNSUPPORTED`, or `NOT_APPLICABLE`. Empty `applies_to` lists SHALL fail with `matrix.empty_applies_to`, pytest invocation failures without JUnit XML SHALL classify active obligations as `ENV_ERROR`, and `custos archive-check` SHALL verify traced targets remain in `openspec/specs/`.

#### Scenario: Unmapped OpenSpec delta scenario fails traceability check
- **WHEN** an active OpenSpec change declares a scenario in its delta spec and `acceptance.yaml` `schema_version: 2` omits it from `requirements`
- **THEN** `custos plan` and `custos verify` SHALL exit with code `1` and emit `traceability.unmapped_scenario`

#### Scenario: Explicitly excluded unsupported matrix cell passes while skipped active cell fails
- **WHEN** a scenario applies to `backend: [postgres, clickhouse]` with `{backend: duckdb}` excluded as `unsupported` with a reason
- **THEN** `custos verify` SHALL classify `duckdb` as `UNSUPPORTED` and pass when active cells pass, whereas runtime `SKIPPED` or `NOT_COLLECTED` SHALL fail with `obligation.unsatisfied`

#### Scenario: Empty applies_to axis is rejected
- **WHEN** a scenario declares `applies_to: {backend: []}`
- **THEN** `custos verify` SHALL exit with code `1` and emit `matrix.empty_applies_to`

#### Scenario: Pytest invocation failure classifies active matrix obligations as ENV_ERROR
- **WHEN** `pytest` fails to start or produces no JUnit XML report due to a configuration or CLI argument error
- **THEN** `custos verify` SHALL classify active matrix obligations as `ENV_ERROR` rather than `NOT_COLLECTED`

#### Scenario: Archived traceability target missing from main specs fails archive-check
- **WHEN** `acceptance.yaml` `schema_version: 2` binds a requirement scenario missing from `openspec/specs/` after archiving
- **THEN** `custos archive-check` SHALL exit with code `1` and emit `archive.traceability_broken`

### Requirement: Consumer-Defined Acceptance Profiles with Monotonic Inheritance
`custos plan --profile NAME` SHALL resolve built-in and `.custos/profiles/` YAML profiles with monotonic `extends`, rejecting cycles (`profile.cycle_detected`), tier or obligation downgrades (`profile.downgrade_forbidden`, including CLI `--tier` below profile `minimum_tier`), and malformed obligation entries (`profile.invalid_obligation`).

#### Scenario: Custom profile extends built-in profile monotonically
- **WHEN** `.custos/profiles/metric.yaml` extends `pure` with `default_tier: R3` and valid obligations
- **THEN** `custos plan` SHALL inherit `pure` checks and apply effective tier `R3`

#### Scenario: Inheritance cycle is rejected
- **WHEN** profile `a` extends `b` and `b` extends `a`
- **THEN** `custos plan` SHALL exit with code `1` and emit `profile.cycle_detected`

#### Scenario: Downgrading parent tier or dropping parent obligations is rejected
- **WHEN** a child profile lowers `default_tier`, drops parent obligations, or CLI `--tier` is lower than profile `minimum_tier`
- **THEN** `custos plan` SHALL exit with code `1` and emit `profile.downgrade_forbidden`

#### Scenario: Malformed profile obligation emits structured error
- **WHEN** a profile declares a non-mapping entry in `obligations` (e.g. a bare string)
- **THEN** `custos plan` SHALL exit with code `2` and emit `profile.invalid_obligation`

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

### Requirement: Reviewer Independence Enforcement
When `[tool.custos].enforce_reviewer_independence = true` or `--enforce-independent-review` is enabled on `verify` or `accept`, `custos` SHALL require `review.json` to declare a non-empty `reviewer_id` that does not match any commit author or committer name or email in `BASE..HEAD`, emitting `review.reviewer_missing` or `review.self_approval_forbidden` with exit code `1`.

#### Scenario: Self-approval matching commit author fails review check
- **WHEN** `review.json` declares a `reviewer_id` matching a commit author email or name in `BASE..HEAD` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL exit with code `1` and emit `review.self_approval_forbidden`

#### Scenario: Independent reviewer passes review check
- **WHEN** `review.json` declares a `reviewer_id` distinct from all commit authors and committers in `BASE..HEAD` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL accept the review verdict

#### Scenario: Missing reviewer_id fails when reviewer independence is enforced
- **WHEN** `review.json` omits `reviewer_id` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL exit with code `1` and emit `review.reviewer_missing`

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

### Requirement: Independent Expectations in Dual-Run Scenarios
`custos dual-run` SHALL support `--scenarios-file PATH` (YAML) declaring scenarios with `command`, optional `id`, and optional `expected` (`exit_code`, `error_codes`). Malformed or missing files SHALL exit with code `2` and `dual_run.invalid_scenarios_file`. If the candidate CLI violates `expected`, `custos dual-run` SHALL exit with code `1` and emit `dual_run.expectation_failed` even when trusted and candidate outcomes match.

#### Scenario: Matching candidate satisfying independent expectations passes dual-run
- **WHEN** `custos dual-run --scenarios-file PATH` runs scenarios whose candidate exit codes and error codes satisfy `expected` and match the trusted CLI
- **THEN** `custos dual-run` SHALL exit with code `0`, report `expectation_met: true`, and write a passing `dual_run` receipt

#### Scenario: Identical failure violating independent expectation fails dual-run
- **WHEN** both trusted and candidate CLIs return exit code `2` for a scenario expecting `exit_code: 0` (or omit a declared `expected.error_codes` entry)
- **THEN** `custos dual-run` SHALL exit with code `1` and emit `dual_run.expectation_failed`

#### Scenario: Malformed or missing scenarios file returns tool error
- **WHEN** `custos dual-run --scenarios-file PATH` is given a missing file or a YAML file without a valid `scenarios` list
- **THEN** `custos dual-run` SHALL exit with code `2` and emit `dual_run.invalid_scenarios_file`

### Requirement: Structured Acceptance Explanation via custos explain
`custos explain` SHALL evaluate the same Git-trusted acceptance obligations as `custos accept` and emit structured sections (`risk`, `frozen_plan`, `obligations`, `review`, `attestation`) plus ordered `next_actions`. It SHALL emit deterministic compact JSON by default (`0` = accepted, `1` = blocked, `2` = tool error) and a readable summary with `--format text`.

#### Scenario: Blocked acceptance explains fixture rebinding and missing profile obligations
- **WHEN** `custos explain` runs on a change with a rebound frozen fixture and an unsatisfied profile obligation
- **THEN** it SHALL exit with code `1`, report `accepted: false`, surface `plan.frozen_dependency_rebound` under `frozen_plan`, mark the missing obligation `WAIT` with an actionable hint, and render `BLOCKED` in `--format text`

#### Scenario: Satisfied acceptance reports ACCEPTED with empty next_actions
- **WHEN** `custos explain` runs on a change whose frozen plan and required stage receipts all pass
- **THEN** it SHALL exit with code `0`, report `accepted: true` with empty `next_actions`, and render `ACCEPTED` in `--format text`

### Requirement: Idempotent Project Scaffolding via custos init
`custos init` SHALL scaffold a valid `[tool.custos]` configuration in `pyproject.toml` without overwriting an existing `[tool.custos]` section unless `--force` is supplied, and SHALL optionally initialize OpenSpec directories (`--openspec`) and sync bundled role skills (`--sync-skills`).

#### Scenario: Scaffolding a repository without existing custos config is idempotent
- **WHEN** `custos init` runs on a repository lacking `[tool.custos]` and is invoked a second time without `--force`
- **THEN** the first run SHALL write `[tool.custos]` (`pyproject_updated: true`) and the second run SHALL leave `pyproject.toml` unchanged (`already_configured: true`, `pyproject_updated: false`)

#### Scenario: Scaffolding with openspec and sync-skills creates directories and installs skills
- **WHEN** `custos init --openspec --sync-skills` runs on a repository
- **THEN** `custos` SHALL create `openspec/specs` and `openspec/changes`, set `openspec = true`, and sync bundled skills into `.agents/skills`

### Requirement: Strict Contract Schema Validation and custos validate CLI
`custos` SHALL validate all five public contract formats (`acceptance`, `profile`, `review`, `receipt`, `scenarios`), rejecting unknown keys (`schema.unknown_key`), missing fields (`schema.missing_field`), and invalid types or values (`schema.invalid_type`, `schema.invalid_value`). `custos validate <path> [--kind ...]` SHALL exit `0` when valid, `1` on schema violations, and `2` on unreadable files.

#### Scenario: Valid golden documents for all five public formats pass custos validate
- **WHEN** `custos validate` runs on valid `acceptance.yaml`, custom profile YAML, `review.json`, stage receipt JSON, and `dual-run` scenarios YAML files
- **THEN** each invocation SHALL exit with code `0` and report `valid: true`

#### Scenario: Unknown key in acceptance.yaml or profile fails validation
- **WHEN** `custos validate` runs on an `acceptance.yaml` or custom profile containing a misspelled top-level key (e.g. `obligatons`)
- **THEN** it SHALL exit with code `1`, report `valid: false`, and emit `schema.unknown_key`

#### Scenario: Malformed or unknown fields in review.json, receipt, or scenarios fail validation
- **WHEN** `custos validate` runs on a `review.json`, stage receipt JSON, or `dual-run` scenarios YAML with missing required fields, wrong types, or unknown keys
- **THEN** it SHALL exit with code `1` and emit structured `schema.*` errors

#### Scenario: Missing or unparseable contract file exits with tool error
- **WHEN** `custos validate` is given a non-existent path or invalid JSON/YAML syntax
- **THEN** it SHALL exit with code `2` and emit `schema.file_missing` or `schema.parse_error`

### Requirement: Two-phase isolated receipt attestation and trust chain
`custos attest` SHALL validate an unsigned stage receipt against the receipt schema and clean Git checkout revisions, set `provenance.trust_boundary` to `"isolated_attestation"`, and write an HMAC-SHA256 signed receipt. Inline-signed receipts SHALL record `trust_boundary = "inline"`. `custos accept` and `custos explain` SHALL report a `trust_chain` summary. Every non-Git subprocess invocation in `custos` SHALL strip both default and custom attestation key environment variables.

#### Scenario: Unsigned receipt attested in isolated job passes accept
- **WHEN** `custos attest` signs an unsigned receipt matching clean `BASE..HEAD` with the signing key set
- **THEN** the signed receipt records `provenance.trust_boundary = "isolated_attestation"` and passes `custos accept --require-attestation`

#### Scenario: Attest rejects SHA mismatch and missing key
- **WHEN** `custos attest` is given a receipt whose `head_sha` does not match the clean checkout, or the signing key env var is unset
- **THEN** `custos attest` fails with `attest.sha_mismatch` (exit `1`) or `attest.key_missing` (exit `2`) respectively

#### Scenario: Custom attestation key stripped from all non-Git subprocesses
- **WHEN** `plan --freeze-instances`, `plan --verify-red`, `dual-run`, or `hygiene` spawns subprocesses with a custom `attestation_key_env` set
- **THEN** the signing key variable is stripped from every child process environment
