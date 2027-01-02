## ADDED Requirements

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
