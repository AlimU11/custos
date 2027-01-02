# Change: Frozen Risk Tier Floor Enforcement and Direct Git Object Reading (v0.3.2)

## Why

Follow-up verification of `v0.3.1` identified one P1 policy bypass and one P3 Windows diagnostic issue:

1. **Q08 (P1) — Frozen risk tier downgrade**: `custos verify` and `custos accept` currently compute `effective_tier` before loading the Git-trusted `PLAN` `acceptance.yaml`. Passing `--tier R2` against a frozen `R3` plan (when the path floor is `R2`), or editing working-tree `acceptance.yaml` to lower `risk_tier` from `R2` to `R1` (when `default_tier = "R1"`), lowers `effective_tier` and bypasses `R2+`/`R3+` gates and frozen-plan checks.
2. **Q09 (P3) — `git show` worktree path sensitivity on Windows**: `show_file_at_rev` invokes `git show <rev>:<path>`, which can fail with `Filename too long` when stat-ing long Windows worktree paths. Reading objects directly via `git cat-file -p <rev>:<path>` avoids worktree `stat()` calls.

## What Changes

- Resolve the Git-trusted `PLAN` `acceptance.yaml` *before* computing `effective_tier` in `custos verify` and `custos accept`, enforcing `effective_tier >= max(path_floor, frozen_plan.risk_tier, profile.minimum_tier)` and rejecting any CLI or working-tree downgrade below the frozen plan tier with `risk.frozen_tier_downgrade` (exit `1`).
- In `custos accept`, reject `verify` receipts whose `effective_tier` is lower than the resolved `effective_tier` (`accept.receipt_tier_insufficient`).
- Switch `show_file_at_rev` in `src/custos/_git.py` from `git show` to `git cat-file -p`.

## Impact

- **Affected specs**: `risk-gated-verification`
- **Risk tier**: `R4` (touches `_git.py`, `_verification/execution.py`, `_verification/acceptance.py`, `_verification/planning.py`)
- **Backward compatibility**: 100% preserved; valid plans and escalations continue to pass unchanged.
