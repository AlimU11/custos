# Tasks: v04-ci-dogfooding-and-dual-run-oracles

- [x] 1. Propose and validate OpenSpec delta spec (`openspec validate --strict`)
- [x] 2. Freeze independent positive and adversarial tests in `tests/test_dual_run_oracles.py` at `PLAN`
- [x] 3. Implement `--scenarios-file` parsing and independent `expected` oracle validation in `src/custos/_verification/dual_run.py` and `src/custos/cli.py`
- [x] 4. Add PR dogfooding (`custos tier` and `custos evidence`) and upgrade GitHub Actions versions in `.github/workflows/ci.yml` and `.github/workflows/release.yml`
- [x] 5. Run full verification (`pytest`, `ruff`, `ty`, `custos doctor`, `custos hygiene`, `custos evidence`, `custos archive-check`) and open PR targeting `master`
