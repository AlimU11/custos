## 1. Freeze Independent Tests (PLAN Commit)
- [ ] 1.1 Write independent tests in `tests/test_dependencies_and_red_phase.py` covering frozen conftest fixtures, frozen local helpers, append-only unused helpers, and `--verify-red` (`bugfix` RED/GREEN/INCONCLUSIVE, `refactor` GREEN)
- [ ] 1.2 Verify new tests fail against `v0.3.1` and commit OpenSpec + frozen tests as `PLAN`

## 2. Implementation
- [ ] 2.1 Create `src/custos/_contracts/dependencies.py` with non-importing AST helper/fixture discovery and drift verification
- [ ] 2.2 Add `freeze_dependencies` config option to `src/custos/config.py` and CLI flags (`--freeze-dependencies`, `--verify-red`, `--change-type`) to `src/custos/cli.py`
- [ ] 2.3 Integrate `frozen_dependencies` and `--verify-red` into `src/custos/_verification/planning.py`, `execution.py`, and `acceptance.py`
- [ ] 2.4 Update `README.md` with `--freeze-dependencies` and `--verify-red` documentation

## 3. Verification & Dogfooding
- [ ] 3.1 Run `ruff check .`, `ty check --error-on-warning`, `pytest`, `openspec validate --strict`, and `custos` dogfooding
