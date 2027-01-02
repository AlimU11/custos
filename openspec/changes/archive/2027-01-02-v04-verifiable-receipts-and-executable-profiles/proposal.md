# Change: v04-verifiable-receipts-and-executable-profiles

## Why

Stage receipts currently carry no cryptographic attestation or execution provenance, `review.json` does not enforce reviewer independence from commit authors, and custom profile obligations (`obligations: [{id, evidence}]`) declared in `acceptance.yaml` are recorded at `PLAN` time without being enforced by `custos accept`.

## What Changes

- Add stdlib HMAC-SHA256 receipt attestation and lightweight execution provenance (`custos_version`, `producer`, optional `ci_run_id`, optional `profile`) across `verify`, `mutate`, `dual-run`, and `hygiene` receipts, with verification in `custos accept --require-attestation` / `[tool.custos].require_attestation`.
- Add optional reviewer independence enforcement (`[tool.custos].enforce_reviewer_independence` / `--enforce-independent-review`) validating `review.json` `reviewer_id` against `BASE..HEAD` commit authors and committers (`review.reviewer_missing`, `review.self_approval_forbidden`).
- Add `custos hygiene --write-receipt PATH` (with optional `--base BASE`) producing SHA-bound `kind: "hygiene"` receipts.
- Enforce Git-trusted `PLAN` profile `obligations: [{id, evidence}]` (`test`, `stand`, `mutate`, `matrix`, `examples`, `review`, `dual_run`) in `custos accept`, blocking acceptance with `accept.missing_obligation` naming `profile:<id> (<evidence>)` when unsatisfied.

## Impact

- Affected specs: `risk-gated-verification`, `hygiene-and-skills`
- Affected code: `src/custos/_git.py`, `src/custos/config.py`, `src/custos/_verification/receipts.py`, `src/custos/_verification/execution.py`, `src/custos/_verification/acceptance.py`, `src/custos/_verification/dual_run.py`, `src/custos/mutations.py`, `src/custos/hygiene.py`, `src/custos/cli.py`
- Risk tier: `R4` (touches core verification, acceptance, and receipt integrity logic)
- Backward compatibility: 100% additive and opt-in; existing unsigned receipts, `review.json` files without `reviewer_id`, and `acceptance.yaml` plans without executable profile obligations continue to pass by default.
