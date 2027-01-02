# Design: Verifiable Receipts, Reviewer Independence, and Executable Profile Obligations

## Context

`custos` keeps runtime dependencies strictly minimal (`pyyaml` + Python 3.12+ stdlib). Receipt attestation and reviewer independence must work offline and in CI with zero new third-party dependencies.

## Decisions

### 1. Canonical HMAC-SHA256 Receipt Attestation & Provenance
- Centralize receipt writing in `src/custos/_verification/receipts.py` (`write_receipt_file`) and route `verify`, `mutate`, `dual-run`, and `hygiene` through it.
- Embed a deterministic `provenance` block (`custos_version`, `producer` = `"ci"` or `"local"`, optional `ci_run_id`, optional `profile`) in every written receipt.
- When `key_env` (default `CUSTOS_ATTESTATION_KEY`, configurable via `[tool.custos].attestation_key_env` or `--attestation-key-env`) is set in the environment, compute HMAC-SHA256 over canonical JSON (`sort_keys=True, separators=(",", ":")`) of the payload excluding `attestation`, and attach:
  ```json
  {"scheme": "hmac-sha256", "key_env": "<VAR>", "digest": "<hex>"}
  ```
- In `custos accept`, when `--require-attestation` or `[tool.custos].require_attestation = true` is active:
  - Missing environment key -> `accept.attestation_key_missing` (exit `2`).
  - Receipt missing `attestation` -> `accept.attestation_missing` (exit `1`).
  - Malformed or mismatched HMAC digest -> `accept.attestation_invalid` (exit `1`).

### 2. Reviewer Independence
- Add `list_commit_identities(repo_root, base, head)` in `src/custos/_git.py` returning lowercased author/committer names and emails across `BASE..HEAD`.
- When `[tool.custos].enforce_reviewer_independence = true` or `--enforce-independent-review` is passed to `verify` or `accept`:
  - `review.json` without non-empty string `reviewer_id` -> `review.reviewer_missing` (exit `1`).
  - `reviewer_id` matching any commit author/committer identity in `BASE..HEAD` -> `review.self_approval_forbidden` (exit `1`).

### 3. `custos hygiene --write-receipt` and Executable Profile Obligations
- Add `--write-receipt PATH`, `--base BASE`, and `--attestation-key-env VAR` to `custos hygiene`. When `--write-receipt` is set, require a clean Git checkout and write a `kind: "hygiene"` SHA-bound receipt containing `head_sha`, optional `base_sha`, `checks`, `violation_count`, `status`, `exit_code`, `provenance`, and optional `attestation`.
- In `custos accept`, read `obligations` from the Git-trusted `PLAN` `acceptance.yaml` (or working-tree `acceptance.yaml` below `R2`) and enforce each entry declaring a recognized `evidence` kind (`test`, `stand`, `mutate`, `matrix`, `examples`, `review`, `dual_run`). Unsatisfied obligations emit `accept.missing_obligation` with `obligation: "profile:<id> (<evidence>)"`.
