## MODIFIED Requirements

### Requirement: Path-Floor Risk Tier Resolution
The CLI SHALL compute the minimum risk tier (`R0`–`R4`) for a clean Git range `BASE..HEAD` from `[tool.custos.risk_floor]` glob patterns, any Git-trusted frozen `PLAN` `risk_tier`, and any profile `minimum_tier`. Escalation above the floor SHALL be allowed, downgrading below the path floor SHALL emit `risk.downgrade_forbidden`, and downgrading below a frozen `PLAN` tier (via `--tier` or working-tree `acceptance.yaml`) SHALL emit `risk.frozen_tier_downgrade`.

#### Scenario: Escalation above path floor is accepted
- **WHEN** changed files match only `R1` path rules and the change declares risk tier `R2`
- **THEN** `custos tier` and `custos verify` SHALL accept the effective tier `R2` and enforce all `R2` gates

#### Scenario: Downgrade below path floor is rejected
- **WHEN** any changed file matches an `R3` path rule and the change declares risk tier `R1` or `R2`
- **THEN** verification SHALL exit with code `1` and emit error code `risk.downgrade_forbidden`

#### Scenario: Downgrade below frozen PLAN tier is rejected
- **WHEN** a Git-trusted `PLAN` freezes `risk_tier: R3` (or `R2`) and `custos verify` or `custos accept` is invoked with `--tier R2` or with working-tree `acceptance.yaml` lowered to `R1`
- **THEN** the command SHALL exit with code `1` and emit error code `risk.frozen_tier_downgrade`

### Requirement: SHA-Bound Stage Receipts and Unified Change Acceptance
`custos verify`, `custos mutate`, and `custos dual-run` SHALL write compact SHA-bound JSON receipts via `--write-receipt PATH`. `custos accept` SHALL require exact `base_sha` and `head_sha` matching on `verify` and `dual_run` receipts, reject `verify` receipts whose `effective_tier` is below the resolved acceptance tier (`accept.receipt_tier_insufficient`), verify `base_sha` on `mutate` receipts when present, and confirm all tier obligations pass before emitting `accepted: true`.

#### Scenario: R3 change acceptance succeeds when all SHA-bound receipts match HEAD
- **WHEN** `custos accept` runs at effective tier `R3` with passing SHA-bound receipts for `stage:local`, `stage:stand`, `mutate`, and an independent `review.json` matching `BASE` and `HEAD`
- **THEN** `custos accept` SHALL exit with code `0` and emit `accepted: true` with `missing_obligations: []`

#### Scenario: Missing or stale stage receipt blocks R3 acceptance
- **WHEN** `custos accept` runs at effective tier `R3` without a `mutate` receipt or with a receipt whose `head_sha` or `base_sha` does not match `BASE..HEAD` (including a `verify` or `dual_run` receipt missing `base_sha`)
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.missing_obligation` or `accept.receipt_sha_mismatch`

#### Scenario: Lower-tier verify receipt is rejected for higher-tier acceptance
- **WHEN** `custos accept` runs at effective tier `R3` with a `verify` receipt recorded at `effective_tier: "R2"`
- **THEN** `custos accept` SHALL exit with code `1`, emit `accepted: false`, and report `accept.receipt_tier_insufficient`
