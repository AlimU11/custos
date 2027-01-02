## ADDED Requirements

### Requirement: Verifiable Receipt Provenance and HMAC-SHA256 Attestation
All receipt producers (`verify`, `mutate`, `dual-run`, `hygiene`) SHALL embed execution `provenance` and, when the configured attestation key env var is set, sign canonical JSON with `hmac-sha256`. `custos accept --require-attestation` (or `[tool.custos].require_attestation = true`) SHALL verify signatures, emitting `accept.attestation_key_missing` (exit `2`), `accept.attestation_missing` (exit `1`), or `accept.attestation_invalid` (exit `1`).

#### Scenario: Signed receipts pass acceptance when attestation is required
- **WHEN** `CUSTOS_ATTESTATION_KEY` is set during `verify` and `custos accept --require-attestation` runs with the same key
- **THEN** `custos accept` SHALL verify the `hmac-sha256` signature, exit with code `0`, and emit `accepted: true`

#### Scenario: Tampered signed receipt fails acceptance
- **WHEN** a signed receipt is modified after signing and passed to `custos accept --require-attestation`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.attestation_invalid`

#### Scenario: Unsigned receipt fails acceptance when attestation is required
- **WHEN** a receipt without an `attestation` block is passed to `custos accept --require-attestation`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.attestation_missing`

#### Scenario: Missing attestation key environment variable exits with tool error
- **WHEN** `custos accept --require-attestation` runs while the configured attestation key environment variable is unset
- **THEN** `custos accept` SHALL exit with code `2` and report `accept.attestation_key_missing`

### Requirement: Reviewer Independence Enforcement
When `[tool.custos].enforce_reviewer_independence = true` or `--enforce-independent-review` is enabled on `verify` or `accept`, `custos` SHALL require `review.json` to declare a non-empty `reviewer_id` that does not match any commit author or committer name or email in `BASE..HEAD`, emitting `review.reviewer_missing` or `review.self_approval_forbidden` with exit code `1`.

#### Scenario: Self-approval matching commit author fails review check
- **WHEN** `review.json` declares a `reviewer_id` matching a commit author email or name in `BASE..HEAD` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL exit with code `1` and emit `review.self_approval_forbidden`

#### Scenario: Independent reviewer passes review check
- **WHEN** `review.json` declares a `reviewer_id` distinct from all commit authors and committers in `BASE..HEAD` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL accept the review verdict

#### Scenario: Missing reviewer_id fails when reviewer independence is enforced
- **WHEN** `review.json` omits `reviewer_id` and `--enforce-independent-review` is enabled
- **THEN** `custos verify` and `custos accept` SHALL exit with code `1` and emit `review.reviewer_missing`

### Requirement: Executable Profile Obligations in Change Acceptance
`custos accept` SHALL read `obligations: [{id, evidence}]` from the Git-trusted `PLAN` `acceptance.yaml` and enforce each declared evidence kind (`test`, `stand`, `mutate`, `matrix`, `examples`, `review`, `dual_run`) against verified SHA-bound receipts and review verdicts, emitting `accept.missing_obligation` naming `profile:<id> (<evidence>)` when unsatisfied.

#### Scenario: Custom profile examples obligation blocks acceptance until hygiene receipt is provided
- **WHEN** a Git-trusted `PLAN` declares a profile obligation `{id: "doc_examples", evidence: "examples"}` and `custos accept` runs without a passing `hygiene` receipt covering `examples`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` for `profile:doc_examples (examples)`

#### Scenario: Providing matching hygiene receipt satisfies custom profile examples obligation
- **WHEN** a Git-trusted `PLAN` declares `{id: "doc_examples", evidence: "examples"}` and `custos accept` receives a passing SHA-bound `hygiene` receipt with `checks.examples == "pass"`
- **THEN** `custos accept` SHALL satisfy `profile:doc_examples (examples)` and emit `accepted: true`
