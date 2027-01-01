# Proposal

## Why

Real-world adoption of `custos` v0.1 across consumer repositories surfaced four concrete lifecycle and ergonomics gaps:
1. Running `custos verify --stage local` and `custos verify --stage stand` on the same commit executes the entire local test suite twice, and a local test failure obscures the stand stage outcome.
2. Upgrading `custos-legis` across patch releases whose bundled `SKILL.md` contents did not change causes `custos doctor` and `custos skills status` to fail with `skills.drift_detected`, forcing noisy manifest-only commits.
3. For `R3` and `R4` changes, `custos verify` validates only a single stage and leaves `stage:stand`, `mutate`, and `dual_run` as external obligations without a unified command to verify full change acceptance for a specific commit SHA.
4. `custos archive-check` verifies `tasks.md`, evidence, and frozen tests, but does not verify that OpenSpec delta requirements/scenarios were preserved in `openspec/specs/` during archive sync.

## What Changes

- **Non-duplicating verification stages (`verify --stage local|stand|all`)**:
  - Add `--stage all` to run shared checks (`evidence`, frozen tests, `review`) and local tests once, followed by `stand_commands`, reporting `checks.local` and `checks.stand` independently.
  - Keep `--stage stand` focused on shared checks plus `stand_commands` without re-running the full local test suite (so local and stand stages can run independently or together via `--stage all`).
- **Content drift vs. version drift for bundled skills**:
  - Distinguish `content_drift` (missing or modified `SKILL.md` files, failing with exit code `1` and `skills.drift_detected`) from `version_drift` (only `custos_version` changed while all skill contents match, reported as informational metadata with exit code `0`).
  - Allow `custos skills sync` to skip rewriting unchanged files unless `--force` is specified, while still updating the manifest when requested.
- **Unified final acceptance command (`custos accept`)**:
  - Add `custos accept [change] --base BASE [--head HEAD] [--frozen PLAN] [--review review.json] [--evidence-dir DIR]` (or explicit SHA-bound stage receipt JSON paths) that verifies all required obligations for the resolved risk tier (`R0`–`R4`) are satisfied for the exact `BASE..HEAD` SHA pair and emits a deterministic `accepted: true|false` verdict.
  - Add `--write-receipt PATH` on `verify` and `mutate` so stage runs can emit compact SHA-bound JSON receipts consumed by `custos accept`.
- **OpenSpec delta scenario preservation in `archive-check`**:
  - Extend `custos archive-check` to inspect `specs/*/spec.md` inside the archived change and verify that every `#### Scenario:` declared under `## ADDED Requirements` or `## MODIFIED Requirements` exists in the corresponding `openspec/specs/<capability>/spec.md`.

## Capabilities

### New Capabilities

_(None — all additions extend existing core capabilities.)_

### Modified Capabilities

- `risk-gated-verification`: Add `--stage all` and non-duplicating `--stage stand`, add SHA-bound stage receipts and `custos accept` final change acceptance, and add OpenSpec delta scenario preservation checks to `custos archive-check`.
- `hygiene-and-skills`: Separate bundled skill `content_drift` from CLI `version_drift` in `custos skills status` and `custos doctor`.

## Impact

- Affected modules: `src/custos/gate.py`, `src/custos/skills.py`, `src/custos/mutations.py`, `src/custos/cli.py`, `tests/test_gate.py`, `tests/test_skills.py`, `tests/test_cli.py`, `README.md`.
- Core runtime dependencies remain unchanged (Python 3.12+ stdlib and `pyyaml` only).
- No breaking changes to existing CLI exit codes (`0`/`1`/`2`) or JSON envelope structure.
