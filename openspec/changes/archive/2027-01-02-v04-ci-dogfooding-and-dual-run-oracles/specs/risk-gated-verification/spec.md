## ADDED Requirements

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
