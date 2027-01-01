## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: SHA-Bound Stage Receipts and Unified Change Acceptance
`custos verify`, `custos mutate`, and `custos dual-run` SHALL write compact SHA-bound JSON receipts via `--write-receipt PATH`. `custos accept` SHALL require exact `base_sha` and `head_sha` matching on `verify` and `dual_run` receipts (rejecting missing `base_sha`), verify `base_sha` on `mutate` receipts when present, and confirm all tier obligations pass before emitting `accepted: true`.

#### Scenario: R3 change acceptance succeeds when all SHA-bound receipts match HEAD
- **WHEN** `custos accept` runs at effective tier `R3` with passing SHA-bound receipts for `stage:local`, `stage:stand`, `mutate`, and an independent `review.json` matching `BASE` and `HEAD`
- **THEN** `custos accept` SHALL exit with code `0` and emit `accepted: true` with `missing_obligations: []`

#### Scenario: Missing or stale stage receipt blocks R3 acceptance
- **WHEN** `custos accept` runs at effective tier `R3` without a `mutate` receipt or with a receipt whose `head_sha` or `base_sha` does not match `BASE..HEAD` (including a `verify` or `dual_run` receipt missing `base_sha`)
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` or `accept.receipt_sha_mismatch`
