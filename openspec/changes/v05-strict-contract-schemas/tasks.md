# Tasks: v05-strict-contract-schemas

- [x] Author OpenSpec delta specs and freeze golden schema tests in `tests/test_contract_schemas.py` at `PLAN`
- [ ] Implement `src/custos/_contracts/schemas.py` validators and `run_validate`
- [ ] Wire `custos validate` in `gate.py` / `cli.py` and integrate fail-fast checks in `profiles.py` and `dual_run.py`
- [ ] Verify all tests, `ruff`, `ty`, `doctor`, `hygiene`, and `evidence` pass
