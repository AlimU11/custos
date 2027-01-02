# Tasks: v041-trust-hardening

- [x] Author OpenSpec delta specs and freeze regression tests in `tests/test_v041_trust_hardening.py` at `PLAN`
- [x] Implement Q12: strip attestation key env vars from candidate-executing subprocesses
- [x] Implement Q13: validate `obligations[].evidence` at `plan`, `verify`, and `accept` (`profile.invalid_evidence`)
- [x] Implement Q10: detect frozen fixture/helper rebinding across `PLAN` and `HEAD` (`plan.frozen_dependency_rebound`)
- [x] Implement Q11: distinguish JUnit `<error>` from `<failure>` and classify setup/fixture errors as `INVALID` in RED-phase
- [x] Bump version to `0.4.1`, update `uv.lock`, `skills`, and `README.md`, and pass full verification suite
