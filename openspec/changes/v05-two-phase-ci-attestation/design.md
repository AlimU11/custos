# Design: Two-Phase CI Attestation and Subprocess Isolation

## `custos attest`

- Implemented as `run_attest` in `src/custos/_verification/receipts.py`, re-exported from `src/custos/gate.py`, and wired in `src/custos/cli.py`.
- Requires a clean Git checkout (`require_clean_checkout`). Resolves `head_sha` (default `HEAD`) and optional `base_sha`.
- Loads `<receipt>` JSON (`attest.receipt_missing` / `attest.receipt_invalid`, exit `2`) and validates it via `validate_receipt_doc` (exit `1` on `schema.*` errors).
- Verifies `head_sha` (and `base_sha` when `--base` is provided and required/present) matches the clean checkout (`attest.sha_mismatch`, exit `1`).
- Requires `key_env` (`--attestation-key-env` or `config.attestation_key_env`) to be set (`attest.key_missing`, exit `2`).
- Updates `provenance` with `trust_boundary = "isolated_attestation"` and optional `actor` from `GITHUB_ACTOR`, signs with HMAC-SHA256, and writes compact deterministic JSON.

## Trust Chain Summary

- `run_accept` collects `plan_sha`, `head_sha`, `receipt_producers`, `trust_boundaries`, and `reviewer_id` into `data.trust_chain`.
- `run_explain` includes `trust_chain` in JSON output and renders a concise `Trust chain:` section in `--format text`.

## Complete Subprocess Key Isolation (Q12a–Q12d)

- Pass `config.attestation_key_env` through `planning.py` (`collect_pytest_nodeids` and `_run_red_phase_check`), `dual_run.py` (`_probe_version` and `_run_cli_scenario`), and `hygiene.py` (`check_wheel_import`, `_uv_build_wheels`, `check_import_boundaries`).
- Enforce with an AST test checking every `subprocess.run` call in `src/custos/` (outside `_git.py` and `git archive`) passes an explicit `env=` keyword argument.
