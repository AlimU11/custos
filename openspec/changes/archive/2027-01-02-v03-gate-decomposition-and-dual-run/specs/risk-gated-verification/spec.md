# Spec Delta

## ADDED Requirements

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
