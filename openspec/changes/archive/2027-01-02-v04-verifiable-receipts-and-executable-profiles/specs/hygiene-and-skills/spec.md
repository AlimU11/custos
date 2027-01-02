## ADDED Requirements

### Requirement: SHA-Bound Hygiene Receipt Production
`custos hygiene` SHALL support `--write-receipt PATH` (with optional `--base BASE` and `--attestation-key-env VAR`) on a clean Git checkout, writing a compact SHA-bound JSON receipt (`kind: "hygiene"`) containing `head_sha`, optional `base_sha`, `checks`, `violation_count`, `status`, `exit_code`, execution `provenance`, and optional HMAC-SHA256 `attestation`.

#### Scenario: Hygiene command writes SHA-bound receipt with checks and provenance
- **WHEN** `custos hygiene --examples --write-receipt PATH` runs on a clean Git checkout
- **THEN** `custos hygiene` SHALL write a JSON receipt with `kind: "hygiene"`, `head_sha`, `checks.examples`, `status`, `exit_code`, and `provenance`
