# Design: v05-strict-contract-schemas

## 1. Centralized Contract Validators (`src/custos/_contracts/schemas.py`)

Implement five pure validation functions returning `list[dict[str, Any]]` (empty when valid):
- `validate_acceptance_doc(doc)` — validates `schema_version` (`1` or `2`), allowed top-level keys, tier enums, `obligations` (delegating to `validate_profile_obligations`), and mapping/list field types.
- `validate_profile_doc(doc, *, profile_name=...)` — validates allowed profile keys, `default_tier`/`minimum_tier` enums, and `obligations`.
- `validate_review_doc(doc)` — validates `verdict`, `base_sha`, `head_sha`, and allowed top-level keys.
- `validate_receipt_doc(doc)` — validates `schema_version`, `kind` (`verify`, `mutate`, `dual_run`, `hygiene`), `status`, `exit_code`, `provenance`, `attestation`, and kind-specific allowed keys.
- `validate_scenarios_doc(doc)` — validates top-level `scenarios` list, per-entry keys (`id`, `command`, `expected`, `description`), and `expected` keys (`exit_code`, `error_codes`).

## 2. Offline Validation CLI (`custos validate`)

Expose `run_validate(path_str, *, kind="auto") -> CommandResult` in `src/custos/_contracts/schemas.py`, re-exported via `custos.gate` and wired in `custos.cli`:
- Detects JSON vs YAML by suffix/content, returning `schema.file_missing` or `schema.parse_error` (exit `2`) when unreadable or malformed.
- Infers `kind` deterministically when `--kind auto` is used.
- Returns exit `0` when valid, `1` when schema violations are detected.

## 3. Fail-Fast Integration

- In `_contracts/profiles.py`: after checking forbidden drop keys (`profile.downgrade_forbidden`), validate unknown keys via `validate_profile_doc` so typos in `.custos/profiles/*.yaml` fail at `custos plan`.
- In `_verification/dual_run.py`: validate parsed scenarios YAML with `validate_scenarios_doc` so unknown keys in `scenarios[]` or `expected` fail fast with `dual_run.invalid_scenarios_file` (exit `2`).
