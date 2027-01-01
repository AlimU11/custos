# Tasks

## 1. Independent Frozen Tests (PLAN)

- [ ] 1.1 Freeze independent tests in `tests/test_gate.py` (or `tests/test_dual_run.py`) covering resilient editable `git_sha`/`dirty` provenance when `git status --porcelain` fails, `custos dual-run` matching outcomes + `R4` `custos accept` integration, `dual_run.unexpected_diff` on unjustified divergence, `--allow-diff` justified divergence, and `custos.gate` public re-export parity; verify new tests fail on `0.2.2` before implementation and commit as `PLAN`.

## 2. Gate Decomposition and Resilient Provenance

- [ ] 2.1 Extract external tool adapters into `src/custos/_adapters/` (`pytest.py`, `unittest.py`, `openspec.py`) with full NumPy docstrings; verify `ruff check .` and `ty check --error-on-warning` pass.
- [ ] 2.2 Extract verification lifecycle modules into `src/custos/_verification/` (`provenance.py`, `planning.py`, `execution.py`, `receipts.py`, `acceptance.py`, `archive.py`), fix independent `git_sha`/`dirty` handling in `provenance.py`, and convert `src/custos/gate.py` into a thin public facade re-exporting all `run_*` APIs; verify all existing `tests/test_gate.py` tests and the new provenance test pass.
- [ ] 2.3 Update `[tool.custos.risk_floor]` in `pyproject.toml` to cover `src/custos/_verification/**` (`R4`) and `src/custos/_adapters/**` (`R3`); verify `custos tier` resolves `R4` for `_verification/` changes.

## 3. Native `custos dual-run` Producer

- [ ] 3.1 Implement `run_dual_run` in `src/custos/_verification/dual_run.py`, re-export from `src/custos/gate.py`, and wire `custos dual-run` in `src/custos/cli.py` with `--base`, `--head`, `--trusted-cmd`, `--candidate-cmd`, repeatable `--scenario`, repeatable `--allow-diff`, and `--write-receipt`; verify all frozen `dual-run` positive and negative tests pass.
- [ ] 3.2 Document `custos dual-run` CLI usage, options, `--allow-diff` syntax, and `R4` workflow in `README.md`; verify `custos hygiene --docs --leaks --wheel --examples` passes.

## 4. End-to-End Verification and Dogfooding

- [ ] 4.1 Run full verification suite (`ruff check .`, `ty check --error-on-warning`, `pytest`, `custos doctor`, `custos hygiene --docs --leaks --wheel --examples`, `custos evidence --base master`) and execute `custos dual-run` comparing trusted vs candidate execution; confirm all checks exit `0`.

## Workflow follow-up

- Archive `v03-gate-decomposition-and-dual-run` via `openspec archive` and verify with `custos archive-check`.
- Open a Pull Request targeting `master` and verify GitHub Actions CI (`verify (3.12)` and `verify (3.13)`) passes before merging (regular merge commit, no squash).
