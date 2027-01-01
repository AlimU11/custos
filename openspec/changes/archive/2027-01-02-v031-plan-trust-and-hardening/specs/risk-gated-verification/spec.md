## MODIFIED Requirements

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
