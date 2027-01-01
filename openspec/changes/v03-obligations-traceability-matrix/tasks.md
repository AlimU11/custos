## 1. Freeze Independent Tests (PLAN Commit)
- [ ] 1.1 Write independent positive and adversarial tests in `tests/test_obligations_matrix.py` covering:
  - Deselected parameterized instance (`-k "not test_adapter[ch]"`) fails with `tests.frozen_instance_not_executed` (`outcome: "not_collected"`)
  - Adding a new parameterized instance after `PLAN` passes (append-only)
  - Dynamic `pytest_generate_tests` instances frozen via `custos plan --freeze-instances` and verified
  - Unmapped OpenSpec delta scenario fails with `traceability.unmapped_scenario`
  - 7-state applicability matrix: explicit `unsupported` cell passes while runtime `skipped` active cell fails with `obligation.unsatisfied`
  - `custos evidence --plan acceptance.yaml` reports `affected_guarantees` when a traced test is modified
  - `custos archive-check` fails with `archive.traceability_broken` if a traced scenario is missing from `openspec/specs/`
  - Strict `BASE..HEAD` receipt binding: `verify` receipt missing `base_sha` fails `custos accept` with `accept.receipt_sha_mismatch`; `custos mutate --base BASE --write-receipt` records `base_sha`
  - Backward compatibility: `acceptance.yaml` `schema_version: 1` continues to pass unchanged
- [ ] 1.2 Verify new tests fail against current `master` and commit OpenSpec + frozen tests as the `PLAN` commit

## 2. Core Contracts & Adapters
- [ ] 2.1 Create `src/custos/_contracts/` (`__init__.py`, `obligations.py`, `applicability.py`, `traceability.py`) with full NumPy docstrings and register `"src/custos/_contracts/**" = "R3"` in `pyproject.toml`
- [ ] 2.2 Extend `src/custos/_adapters/pytest.py` with `collect_pytest_nodeids`, `parse_junit_instance_outcomes`, and `check_frozen_instances_executed`
- [ ] 2.3 Extend `src/custos/_adapters/openspec.py` with `extract_requirements_and_scenarios`

## 3. Lifecycle Integration & Strict Receipts
- [ ] 3.1 Integrate `schema_version: 2`, `--freeze-instances` / `[tool.custos].freeze_instances`, `frozen_instances` Git reconstruction, traceability, and 7-state matrix into `config.py`, `_verification/planning.py`, `_verification/execution.py`, and `_verification/archive.py`
- [ ] 3.2 Integrate `--plan` / `affected_guarantees` into `evidence.py` and `cli.py`
- [ ] 3.3 Add optional `--base` to `mutations.py` / `cli.py` and enforce strict `base_sha` matching for `verify` and `dual_run` receipts in `_verification/acceptance.py`
- [ ] 3.4 Update `README.md` with `schema_version: 2`, `--freeze-instances`, traceability/matrix overview, and `mutate --base`

## 4. Verification & Dogfooding
- [ ] 4.1 Run `ruff check .`, `ty check --error-on-warning`, `pytest`, `openspec validate --strict`, and full `custos` dogfooding (`doctor`, `hygiene`, `tier`, `evidence`, `archive-check`)
