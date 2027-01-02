# Proposal: v041-trust-hardening

## Why

Independent qualification of `custos-legis 0.4.0` identified four P1 trust-boundary gaps:

1. **Q10 — Nested `conftest.py` fixture rebinding:** Adding a nearer `conftest.py` after `PLAN` overrides a frozen fixture at runtime without modifying the original frozen definition.
2. **Q11 — Broken test setup classified as RED:** Pytest JUnit `<error>` elements (such as missing fixtures or setup errors) were mapped to `"failed"`, allowing broken tests to satisfy `plan --verify-red --change-type bugfix`.
3. **Q12 — Attestation key inherited by candidate subprocesses:** Test and verification subprocesses inherited `CUSTOS_ATTESTATION_KEY` (or custom `--attestation-key-env`) from the parent environment.
4. **Q13 — Unknown profile obligation evidence silently ignored:** Typos or unsupported values in `obligations[].evidence` were skipped during profile resolution and acceptance, silently dropping required obligations.

## What Changes

- Strip configured attestation key environment variables from all candidate-executing subprocess environments (`pytest`, `unittest`, `stand_commands`, `hygiene`, `mutations`, `red-phase`).
- Strictly validate `obligations[].evidence` against the supported evidence vocabulary (`test`, `stand`, `mutate`, `matrix`, `examples`, `review`, `dual_run`) at `plan`, `verify`, and `accept`, emitting `profile.invalid_evidence`.
- Re-resolve frozen test dependency bindings at `HEAD` against `PLAN` Git objects and emit `plan.frozen_dependency_rebound` when a frozen fixture or helper resolves to a different file path.
- Distinguish JUnit `<error>` (`"error"`) from `<failure>` (`"failed"`) in the pytest adapter so setup/fixture errors classify as `INVALID` (`plan.red_phase_invalid`) during RED-phase verification while still failing regular `verify`.
