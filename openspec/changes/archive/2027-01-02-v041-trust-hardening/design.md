# Design: v041-trust-hardening

## 1. Subprocess Attestation Key Isolation (Q12)

Add `sanitized_subprocess_env(*, extra=None, key_env=DEFAULT_ATTESTATION_KEY_ENV)` in `custos._verification.receipts` returning a copy of `os.environ` with `DEFAULT_ATTESTATION_KEY_ENV` and `key_env` removed, merged with optional `extra`. Apply it to all subprocesses executing candidate code or tests (`_adapters/pytest.py`, `_adapters/unittest.py`, `_verification/execution.py`, `_verification/planning.py`, `mutations.py`, `hygiene.py`).

## 2. Strict Profile Obligation Evidence Validation (Q13)

Define `VALID_OBLIGATION_EVIDENCE: frozenset[str]` in `custos._contracts.profiles` containing `("test", "stand", "mutate", "matrix", "examples", "review", "dual_run")`, plus a shared `validate_profile_obligations(raw_obligations, profile_name=...)` helper returning structured `profile.invalid_evidence` errors for missing/empty/unknown `evidence` and conflicting duplicate `id` entries. Enforce it in:
- `profiles.py` (`resolve_profile` -> `plan`),
- `execution.py` (`run_verify`),
- `acceptance.py` (`run_accept`).

## 3. Frozen Dependency Rebinding Detection (Q10)

Extend `custos._contracts.dependencies` with `collect_frozen_dependency_bindings(frozen_inventory, read_source)` and `check_frozen_dependency_bindings(frozen_inventory, read_plan_source, read_head_source)`. For every frozen test in `PLAN`, compare resolved `(symbol_name, kind) -> definition_path` between `PLAN` and `HEAD`. When a frozen dependency resolves to a different path at `HEAD` (e.g. `tests/conftest.py::reference` -> `tests/unit/conftest.py::reference`), emit `plan.frozen_dependency_rebound` with `test`, `symbol`, `kind`, `expected`, and `observed`. Invoke it from `check_frozen_dependencies_at_rev` in both `verify` and `accept` when `plan_sha` and `frozen_inventory` are available.

## 4. Pytest Setup Error vs Assertion Failure in RED-Phase (Q11)

Update `parse_junit_instance_outcomes` in `custos._adapters.pytest` to map `<error>` to `"error"` and `<failure>` to `"failed"`. Treat `"error"` as a failure in `check_frozen_instances_executed` and matrix evidence evaluation (`FAILED`), while classifying `"error"` as `INVALID` in `_run_red_phase_check` (`plan.red_phase_invalid`).
