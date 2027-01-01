## ADDED Requirements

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
