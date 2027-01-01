# Tasks

## 1. Non-Duplicating Verification Stages (`local` | `stand` | `all`)

- [x] 1.1 Freeze independent tests in `tests/test_gate.py` covering `--stage stand` (does not execute local test runner), `--stage all` (runs shared checks once, executes both local tests and `stand_commands`, reports separate `checks.local` and `checks.stand`, and clears `stage:stand` from `remaining_obligations`), and CLI `--stage all` parsing in `tests/test_cli.py`; verify tests fail before implementation.
- [x] 1.2 Implement `--stage all` and non-duplicating `--stage stand` in `src/custos/gate.py` and `src/custos/cli.py`, update `README.md`, and verify `pytest tests/test_gate.py tests/test_cli.py` passes.

## 2. Skill Content Drift vs. Version Drift

- [ ] 2.1 Freeze independent tests in `tests/test_skills.py` and `tests/test_gate.py` covering CLI version bump with identical skill contents (`status == "version_behind"`, `content_drift is False`, `version_drift is True`, `doctor` and `skills status` exit `0`), modified/missing skill content (`content_drift is True`, exit `1`, `skills.drift_detected`), and idempotent `skills sync` (skips rewriting manifest when content matches unless `--force` is passed); verify tests fail before implementation.
- [ ] 2.2 Implement `content_drift`/`version_drift` separation and `--force` sync flag in `src/custos/skills.py` and `src/custos/cli.py`, update `README.md`, and verify `pytest tests/test_skills.py tests/test_gate.py` passes.

## 3. SHA-Bound Stage Receipts and `custos accept`

- [ ] 3.1 Freeze independent tests in `tests/test_gate.py`, `tests/test_mutations.py`, and `tests/test_cli.py` covering `--write-receipt` on `verify` and `mutate`, passing `custos accept` across `R1`–`R4` with matching SHA-bound receipts, and rejection on missing obligation (`accept.missing_obligation`), stale receipt SHA (`accept.receipt_sha_mismatch`), or failed receipt (`accept.receipt_failed`); verify tests fail before implementation.
- [ ] 3.2 Implement `--write-receipt` in `src/custos/gate.py`, `src/custos/mutations.py`, and `src/custos/cli.py`, implement `run_accept` and `custos accept` CLI subcommand, document in `README.md`, and verify `pytest tests/test_gate.py tests/test_mutations.py tests/test_cli.py` passes.

## 4. OpenSpec Delta Scenario Preservation in `archive-check`

- [ ] 4.1 Freeze independent tests in `tests/test_gate.py` covering `custos archive-check` passing when all `ADDED`/`MODIFIED` delta scenarios exist in `openspec/specs/` and failing with `archive.scenario_lost` when a scenario or capability spec is missing; verify tests fail before implementation.
- [ ] 4.2 Implement delta-to-main scenario verification in `run_archive_check` (`src/custos/gate.py`) and verify `pytest tests/test_gate.py` passes.

## 5. Full Verification and Release Readiness

- [ ] 5.1 Run full static, unit, and dogfooding checks (`ruff check .`, `ty check --error-on-warning`, `pytest`, `custos doctor`, `custos hygiene --docs --leaks --wheel --examples`, `custos evidence --base master`) and verify all exit `0`.

## Workflow follow-up

- Open a Pull Request targeting `master`, verify GitHub Actions CI (`verify (3.12)` and `verify (3.13)`) passes, and merge without squash.
- Archive `v02-lifecycle-ergonomics` via OpenSpec after merge/review requirements are satisfied and run `custos archive-check`.
