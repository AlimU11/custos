# Change: PLAN Trust Boundary Hardening and Qualification Fixes (v0.3.1)

## Why

Independent qualification of `custos-legis 0.3.0` uncovered two P1 trust-boundary gaps in `acceptance.yaml` `schema_version: 2` plus five P2/P3 edge cases:

1. **Q01/Q02 (P1) — `PLAN` self-reference conflict and mutable matrix after `PLAN`**: `custos plan` writes `plan_sha = P` before `acceptance.yaml` is committed in `A`. Passing `--frozen P` cannot read `acceptance.yaml` from Git at `P` and fell back to the working tree, allowing post-`PLAN` edits to `frozen_instances`, `requirements`, `dimensions`, or `excluded` to pass `verify` and `accept`.
2. **Q03 (P2) — Empty applicability axis**: `applies_to: {backend: []}` silently passed with zero active obligations.
3. **Q04 (P2) — Static `@pytest.mark.parametrize` append-only extension**: Adding a new literal parameter value to a frozen `@pytest.mark.parametrize` list triggered `plan.frozen_test_modified`.
4. **Q05 (P2) — `ENV_ERROR` vs `NOT_COLLECTED`**: Pytest invocation/configuration errors (missing JUnit XML) were misclassified as `NOT_COLLECTED` instead of `ENV_ERROR`.
5. **Q06 (P2) — `dual-run` scenario ID delimiter collision**: `scenario:0` conflicted with `<key>:<reason>` splitting in `--allow-diff`.
6. **Q07 (P3) — Profile obligation validation & `minimum_tier`**: Non-mapping items in `obligations` raised `AttributeError` (`cli.unexpected_error`), and profiles lacked a non-overridable `minimum_tier`.

## What Changes

- Support external `--frozen PLAN` pointing to the commit containing committed `acceptance.yaml` (`BASE <= expectations_sha <= PLAN <= HEAD`), reconstruct all protected `acceptance.yaml` fields from Git at `PLAN`, and reject any post-`PLAN` weakening (`plan.acceptance_tampered`).
- Reject empty `applies_to` lists with `matrix.empty_applies_to`.
- Allow strictly append-only literal list extensions in `@pytest.mark.parametrize` when function body, signature, other decorators, and all prior literal parameters are preserved verbatim.
- Return `detailed_outcomes = None` from `run_pytest_detailed` when pytest fails to execute/produce JUnit XML so matrix obligations classify as `ENV_ERROR`.
- Use `scenario-<idx>` IDs in `custos dual-run` so `--allow-diff "scenario-0:reason"` works unambiguously.
- Emit structured `profile.invalid_obligation` for malformed profile `obligations` entries and enforce optional profile `minimum_tier` against CLI `--tier` downgrades.

## Impact

- **Affected specs**: `risk-gated-verification`
- **Risk tier**: `R4` (touches `_verification/`, `_contracts/`, `_adapters/`)
- **Backward compatibility**: 100% preserved for `schema_version: 1` and existing `0.3.0` workflows.
