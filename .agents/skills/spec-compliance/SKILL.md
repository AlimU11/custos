---
name: spec-compliance
description: Verify implementation fidelity against OpenSpec requirements, scenarios, and frozen acceptance plans.
---

# Spec Compliance

Audit an implementation against its OpenSpec `proposal.md`, `specs/`, `design.md`, `tasks.md`, and `acceptance.yaml` to ensure every requirement and negative scenario is genuinely satisfied.

## When to use

- Before marking an OpenSpec change ready for review or archiving (`R2+`).
- When acting as an independent reviewer producing a SHA-bound `review.json` (`R3+`).

## Procedure

1. **Check workspace and risk tier**:
   ```console
   custos doctor
   custos tier --base BASE
   ```
   Confirm the OpenSpec root is isolated inside the Git checkout and the declared tier meets or exceeds the path floor.
2. **Trace every `SHALL` requirement and scenario**:
   - Read each `specs/<capability>/spec.md` requirement and every `WHEN`/`THEN` scenario.
   - Map each scenario (especially negative and adversarial ones) to a concrete passing test in `tests/`.
   - Flag any requirement that is silently narrowed, deferred, or only tested with mocks.
3. **Audit evidence integrity**:
   ```console
   custos evidence --base BASE
   ```
   Verify zero unexpected test deletions, assertion-body weakenings, added `skip`/`xfail` suppressions, or added test doubles.
4. **Verify frozen plan and gate**:
   ```console
   custos verify <change> --base BASE --frozen PLAN [--review review.json]
   ```
   Confirm `acceptance.yaml` matches the committed `PLAN` SHA and all frozen tests remain intact.
5. **Check task completion**:
   - Confirm every `- [x]` item in `tasks.md` corresponds to verified code and tests in `BASE..HEAD`.

## Output format

Produce a concise compliance matrix:
- **Covered**: requirement/scenario -> test path and symbol.
- **Gaps**: missing, partial, or weakly tested scenarios (blocking).
- **Verdict**: `pass` or `fail` with exact `base_sha` and `reviewed_sha` (`HEAD`).

## Exit criteria

- 100% of `SHALL` requirements and adversarial scenarios are backed by passing, non-weakened tests.
- `custos verify` exits `0` on a clean checkout.
