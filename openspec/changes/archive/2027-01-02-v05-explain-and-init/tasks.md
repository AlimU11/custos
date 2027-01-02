# Tasks: v05-explain-and-init

- [x] Author OpenSpec delta specs and freeze tests in `tests/test_explain_and_init.py` at `PLAN`
- [x] Implement `src/custos/_verification/explain.py` (`run_explain`, `format_explain_text`, `run_init`)
- [x] Re-export `run_explain` and `run_init` in `src/custos/gate.py` and wire `explain` / `init` in `src/custos/cli.py`
- [x] Verify all unit/integration tests, `ruff`, `ty`, `doctor`, `hygiene`, and `evidence` pass
