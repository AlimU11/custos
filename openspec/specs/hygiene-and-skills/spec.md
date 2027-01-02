# hygiene-and-skills Specification

## Purpose

Enforce repository hygiene (public NumPy docstrings, forbidden-pattern leak scans, isolated wheel import, documentation examples, optional import-boundary checks) and manage versioned role skill pack synchronization.

## Requirements

### Requirement: Public NumPy Docstring and Pattern Hygiene
`custos hygiene` SHALL verify via AST that public Python modules, classes, functions, and annotated dataclass fields include English NumPy-style docstrings when enabled, and SHALL scan tracked files against configured forbidden regular expressions.

#### Scenario: Missing public docstring is reported
- **WHEN** a public class or function in a configured source package lacks a docstring or omits a `Parameters`/`Attributes` section for non-self parameters
- **THEN** `custos hygiene --docs` SHALL exit with code `1` and report the exact symbol path

#### Scenario: Forbidden pattern match fails leak scan
- **WHEN** a tracked file matches any pattern in `[tool.custos.hygiene].forbid_regex`
- **THEN** `custos hygiene --leaks` SHALL exit with code `1` and report the matching file path

### Requirement: Isolated Wheel and Documentation Example Verification
`custos hygiene --wheel` and `custos hygiene --examples` SHALL verify that the built wheel imports cleanly in an isolated virtual environment without optional dependencies and that configured documentation code examples execute cleanly against the installed wheel.

#### Scenario: Optional dependency imported at module top level fails wheel check
- **WHEN** a package imports an undeclared optional dependency at top-level import time
- **THEN** `custos hygiene --wheel` SHALL exit with code `1` and report the import failure

#### Scenario: Multi-package workspace wheels are verified together
- **WHEN** a repository defines `[tool.uv.workspace].members` or `[tool.custos.hygiene].wheel_packages` with interdependent workspace packages
- **THEN** `custos hygiene --wheel` SHALL build all workspace wheels and install them together into the isolated environment before importing every package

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

### Requirement: Pluggable Documentation Example Handlers
`custos hygiene --examples` SHALL support consumer-configured handlers under `[[tool.custos.hygiene.example_handlers]]` with `language`, `command`, `modes`, and `default_mode`. It SHALL parse Markdown fence attributes (`custos:mode=<mode>`), skip `fragment` blocks unless `fragment` is listed in `modes`, write each block to a temporary file, expand `{python}`, `{mode}`, `{example}`, `{source_file}`, and `{block_index}`, and fail with `hygiene.docs_example_failed` on non-zero exit.

#### Scenario: Custom YAML handler executes validate, compile, execute, expect_error, and skips fragment
- **WHEN** `[[tool.custos.hygiene.example_handlers]]` configures `language = "yaml"` with `modes = ["validate", "compile", "execute", "expect_error"]` and `default_mode = "validate"`, and a Markdown file contains blocks for all five modes including `custos:mode=fragment`
- **THEN** `custos hygiene --examples` SHALL invoke the handler for `validate`, `compile`, `execute`, and `expect_error` with matching `{mode}` values, skip `fragment`, and exit with code `0` when all invoked blocks return `0`

#### Scenario: Failing custom documentation example reports block details
- **WHEN** a configured handler exits non-zero for a fenced block in a configured documentation file
- **THEN** `custos hygiene --examples` SHALL exit with code `1` and emit `hygiene.docs_example_failed` identifying the file path, language, mode, and block index

### Requirement: SHA-Bound Hygiene Receipt Production
`custos hygiene` SHALL support `--write-receipt PATH` (with optional `--base BASE` and `--attestation-key-env VAR`) on a clean Git checkout, writing a compact SHA-bound JSON receipt (`kind: "hygiene"`) containing `head_sha`, optional `base_sha`, `checks`, `violation_count`, `status`, `exit_code`, execution `provenance`, and optional HMAC-SHA256 `attestation`.

#### Scenario: Hygiene command writes SHA-bound receipt with checks and provenance
- **WHEN** `custos hygiene --examples --write-receipt PATH` runs on a clean Git checkout
- **THEN** `custos hygiene` SHALL write a JSON receipt with `kind: "hygiene"`, `head_sha`, `checks.examples`, `status`, `exit_code`, and `provenance`
