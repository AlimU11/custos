# Design: Independent Dual-Run Expectations and CI Dogfooding

## Context

`custos dual-run` compares a trusted reference CLI against a candidate CLI across control scenarios. Pure equivalence testing cannot catch a bug shared by both CLIs or a misconfigured scenario where both CLIs return exit code `2`.

## Decisions

### 1. Declarative `--scenarios-file PATH` with Independent Oracles
- Support a YAML file with a top-level `scenarios` list where each entry declares:
  - `command` (required non-empty string)
  - `id` (optional non-empty string, defaulting to `scenario-<idx>`)
  - `expected` (optional mapping supporting `exit_code: int` and `error_codes: list[str]`)
- Reject missing, unreadable, or malformed scenario files with exit code `2` and `dual_run.invalid_scenarios_file`.
- After running both trusted and candidate CLIs, evaluate `expected` against the candidate outcome:
  - If `expected.exit_code` is specified and `candidate_exit_code != expected.exit_code`, fail with `dual_run.expectation_failed`.
  - If `expected.error_codes` is specified and either `expected.error_codes == []` with non-empty `candidate_errors`, or any expected code is absent from `candidate_errors`, fail with `dual_run.expectation_failed`.
- `dual_run.expectation_failed` is never suppressed by `--allow-diff` or by `trusted == candidate`.

### 2. PR Dogfooding and Workflow Actions Upgrade
- In `.github/workflows/ci.yml`, add a PR-only step (`if: github.event_name == 'pull_request'`) executing `uv run custos tier --base "origin/${{ github.base_ref }}"` and `uv run custos evidence --base "origin/${{ github.base_ref }}"`.
- Update GitHub Actions (`actions/checkout`, `astral-sh/setup-uv`, `actions/upload-artifact`, `actions/download-artifact`) in `ci.yml` and `release.yml` to current Node 24-compatible major versions.
