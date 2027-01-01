# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

### Requirement: SHA-Bound Stage Receipts and Unified Change Acceptance
`custos verify` and `custos mutate` SHALL support writing compact SHA-bound JSON receipts via `--write-receipt PATH`, and `custos accept` SHALL verify that all required obligations for the resolved risk tier (`R0`–`R4`) have passing receipts bound to the exact `BASE..HEAD` commit pair before emitting `accepted: true`.

#### Scenario: R3 change acceptance succeeds when all SHA-bound receipts match HEAD
- **WHEN** `custos accept` runs at effective tier `R3` with passing SHA-bound receipts for `stage:local`, `stage:stand`, `mutate`, and an independent `review.json` matching `BASE` and `HEAD`
- **THEN** `custos accept` SHALL exit with code `0` and emit `accepted: true` with `missing_obligations: []`

#### Scenario: Missing or stale stage receipt blocks R3 acceptance
- **WHEN** `custos accept` runs at effective tier `R3` without a `mutate` receipt or with a receipt whose `head_sha` does not match `HEAD`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` or `accept.receipt_sha_mismatch`

### Requirement: OpenSpec Delta Scenario Preservation in Archive Check
`custos archive-check` SHALL inspect delta specification files (`specs/**/spec.md`) in the archived change and verify that every `#### Scenario:` declared under `## ADDED Requirements` or `## MODIFIED Requirements` is present in the corresponding main specification under `openspec/specs/`.

#### Scenario: Lost scenario during OpenSpec archive sync fails archive-check
- **WHEN** an archived change declares `#### Scenario: X` under `## ADDED Requirements` in `specs/example/spec.md` and `openspec/specs/example/spec.md` omits `#### Scenario: X`
- **THEN** `custos archive-check` SHALL exit with code `1` and emit error code `archive.scenario_lost`
