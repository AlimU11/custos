## 1. Freeze Independent Tests (PLAN Commit)
- [ ] 1.1 Write independent tests in `tests/test_v031_hardening.py` covering Q01–Q07
- [ ] 1.2 Verify new tests fail against `v0.3.0` and commit OpenSpec + frozen tests as `PLAN`

## 2. Implementation (Q01–Q07)
- [ ] 2.1 Implement Git-trusted `PLAN` `acceptance.yaml` reconstruction, `expectations_sha`, and full protected-field tamper detection (Q01/Q02) in `_verification/planning.py`, `_verification/execution.py`, and `_verification/acceptance.py`
- [ ] 2.2 Implement `matrix.empty_applies_to` rejection (Q03) in `_contracts/applicability.py`
- [ ] 2.3 Implement static append-only `@pytest.mark.parametrize` AST check (Q04) in `_verification/planning.py`
- [ ] 2.4 Return `None` detailed outcomes when pytest fails to execute/produce JUnit XML (Q05) in `_adapters/pytest.py` and `_verification/execution.py`
- [ ] 2.5 Change `dual-run` scenario IDs to `scenario-<idx>` (Q06) in `_verification/dual_run.py`
- [ ] 2.6 Add `profile.invalid_obligation` validation and `minimum_tier` enforcement (Q07) in `_contracts/profiles.py` and `_verification/planning.py`

## 3. Verification & Release Prep
- [ ] 3.1 Run `ruff check .`, `ty check --error-on-warning`, `pytest`, `openspec validate --strict`, and `custos` dogfooding
- [ ] 3.2 Archive change, bump version to `0.3.1`, sync skills, and open PR
