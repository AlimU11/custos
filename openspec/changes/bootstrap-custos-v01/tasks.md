# Tasks: Bootstrap custos v0.1

## 1. Configuration and Core CLI Skeleton
- [x] 1.1 Implement `src/custos/config.py` to load `[tool.custos]` from `pyproject.toml`, resolve path-floor risk tiers (`R0`–`R4`), and validate configuration errors.
- [x] 1.2 Implement `src/custos/cli.py` with uniform JSON/text formatting and exit codes (`0`/`1`/`2`) across `doctor`, `tier`, `plan`, `verify`, `archive-check`, `evidence`, `hygiene`, `mutate`, and `skills`.

## 2. AST Evidence Review and Semantic Mutation Oracle
- [x] 2.1 Implement `src/custos/evidence.py` for non-importing Git-object AST diffing (`pytest` and `unittest`), including assertion-body modification detection, suppressions, and test doubles.
- [x] 2.2 Implement `src/custos/mutations.py` with 4-state (`KILLED`, `SURVIVED`, `INVALID`, `INCONCLUSIVE`) classification and clean-checkout enforcement.
- [x] 2.3 Add `tests/test_evidence.py` and `tests/test_mutations.py` covering positive and adversarial counterexamples.

## 3. Risk-Gated OpenSpec Verification (`gate`)
- [x] 3.1 Bundle default OpenSpec schema and profiled `acceptance.yaml` templates (`pure`, `io`, `storage`, `optimizer`, `cli`) under `src/custos/schemas/`.
- [x] 3.2 Implement `src/custos/gate.py` for `doctor`, `tier`, `plan` (append-only AST test freeze), `verify` (`R0`–`R4`, SHA-bound `review.json` for `R3+`, `pytest`/`unittest` subprocess adapters), and `archive-check`.
- [x] 3.3 Add Stage-0 self-tests in `tests/test_gate.py` using isolated temporary Git repositories for parent-root rejection, risk downgrade, frozen-test weakening, stale `review.json`, and dirty checkouts.

## 4. Hygiene Checks and Bundled Skill Pack
- [ ] 4.1 Implement `src/custos/hygiene.py` for public NumPy docstring AST checks, forbidden-regex leak scanning, isolated wheel import checks, documentation example execution, and opt-in `tach` subprocess adapter.
- [ ] 4.2 Author the 8 concise, tool-agnostic role skills under `skills/<name>/SKILL.md` (`architecture-audit`, `api-design`, `api-audit`, `change-workflow`, `systematic-debugging`, `spec-compliance`, `code-review`, `release-audit`).
- [ ] 4.3 Implement `src/custos/skills.py` (`skills sync`, `skills status`) with manifest tracking and wire drift checks into `custos doctor`.
- [ ] 4.4 Add `tests/test_hygiene.py` and `tests/test_skills.py`.

## 5. Dogfooding and Release Readiness
- [ ] 5.1 Run `ruff`, `ty`, `pytest`, and `custos` dogfooding (`doctor`, `hygiene`, `evidence`) against `custos` itself.
- [ ] 5.2 Add minimal GitHub Actions CI workflow running tests, clean wheel install, and `custos` self-checks.
