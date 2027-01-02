# Change: v04-ci-dogfooding-and-dual-run-oracles

## Why

`custos dual-run` currently only checks whether trusted and candidate CLIs agree with each other; if both CLIs fail identically with an unintended exit code or error code, `dual-run` reports a false pass. Additionally, repository CI does not yet dogfood `custos tier` and `custos evidence` on Pull Requests and still pins older GitHub Actions major versions that emit Node 20 deprecation warnings.

## What Changes

- Add `--scenarios-file PATH` (YAML) to `custos dual-run` supporting named scenarios with optional independent `expected` oracles (`exit_code`, `error_codes`).
- Fail `custos dual-run` with exit code `1` and `dual_run.expectation_failed` whenever the candidate CLI violates `expected`, even when trusted and candidate CLIs produce identical output (and regardless of `--allow-diff`).
- Fail with exit code `2` and `dual_run.invalid_scenarios_file` when `--scenarios-file` is missing, unreadable, or malformed.
- Add PR dogfooding steps (`custos tier` and `custos evidence` against `origin/${{ github.base_ref }}`) to `.github/workflows/ci.yml`.
- Upgrade GitHub Actions major versions in `.github/workflows/ci.yml` and `.github/workflows/release.yml` to eliminate Node 20 deprecation annotations.

## Impact

- Affected specs: `risk-gated-verification`
- Affected code: `src/custos/_verification/dual_run.py`, `src/custos/cli.py`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`
- Risk tier: `R4` (touches dual-run verification and `.github/workflows/**`)
- Backward compatibility: 100% additive; existing `--scenario` and `--allow-diff` invocations continue to behave identically.
