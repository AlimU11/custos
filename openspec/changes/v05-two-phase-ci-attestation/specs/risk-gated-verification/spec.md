## ADDED Requirements

### Requirement: Two-phase isolated receipt attestation and trust chain
`custos attest` SHALL validate an unsigned stage receipt against the receipt schema and clean Git checkout revisions, set `provenance.trust_boundary` to `"isolated_attestation"`, and write an HMAC-SHA256 signed receipt. Inline-signed receipts SHALL record `trust_boundary = "inline"`. `custos accept` and `custos explain` SHALL report a `trust_chain` summary. Every non-Git subprocess invocation in `custos` SHALL strip both default and custom attestation key environment variables.

#### Scenario: Unsigned receipt attested in isolated job passes accept
- **WHEN** `custos attest` signs an unsigned receipt matching clean `BASE..HEAD` with the signing key set
- **THEN** the signed receipt records `provenance.trust_boundary = "isolated_attestation"` and passes `custos accept --require-attestation`

#### Scenario: Attest rejects SHA mismatch and missing key
- **WHEN** `custos attest` is given a receipt whose `head_sha` does not match the clean checkout, or the signing key env var is unset
- **THEN** `custos attest` fails with `attest.sha_mismatch` (exit `1`) or `attest.key_missing` (exit `2`) respectively

#### Scenario: Custom attestation key stripped from all non-Git subprocesses
- **WHEN** `plan --freeze-instances`, `plan --verify-red`, `dual-run`, or `hygiene` spawns subprocesses with a custom `attestation_key_env` set
- **THEN** the signing key variable is stripped from every child process environment
