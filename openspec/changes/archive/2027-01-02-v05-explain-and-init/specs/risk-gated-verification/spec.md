## ADDED Requirements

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
