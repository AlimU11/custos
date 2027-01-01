# Spec Delta

## MODIFIED Requirements

### Requirement: Bundled Skill Pack Synchronization
`custos skills sync` SHALL install or update the bundled role `SKILL.md` files into a target directory with a version manifest without overwriting unrelated project-local skills, and `custos doctor` and `custos skills status` SHALL distinguish content drift (`missing` or `modified` skill files, failing with exit code `1` and `skills.drift_detected`) from CLI version-only mismatch (`version_behind` with identical skill contents, succeeding with exit code `0` and reporting `version_drift: true`).

#### Scenario: Sync preserves project-local skills
- **WHEN** `custos skills sync` runs against a target directory containing an unrelated local skill
- **THEN** the bundled skills SHALL be updated and the unrelated local skill SHALL remain untouched

#### Scenario: CLI version bump with identical skill contents does not fail doctor
- **WHEN** installed `custos` has a newer version than `.custos-skills-manifest.json` while every synced `SKILL.md` file matches the bundled content hash
- **THEN** `custos doctor` and `custos skills status` SHALL exit with code `0`, report `content_drift: false` and `version_drift: true`, and omit `skills.drift_detected`

#### Scenario: Modified or missing bundled skill still fails with content drift
- **WHEN** any managed `SKILL.md` file is missing or differs from the bundled content hash
- **THEN** `custos doctor` and `custos skills status` SHALL exit with code `1`, report `content_drift: true`, and emit `skills.drift_detected`
