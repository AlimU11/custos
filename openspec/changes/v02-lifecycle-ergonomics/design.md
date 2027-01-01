# Design

## Context

See `proposal.md` for motivation and scope. All changes live inside the existing zero-bloat core (`pyyaml` + Python 3.12+ stdlib) and preserve deterministic JSON stdout and uniform exit codes (`0` = pass, `1` = policy/verification fail, `2` = tool/input error).

## Goals / Non-Goals

**Goals:**
- Eliminate duplicate local test execution when running local and stand verification on the same commit.
- Decouple bundled skill content integrity from CLI patch-version bumps.
- Provide a deterministic, tamper-evident `custos accept` gate that aggregates SHA-bound stage receipts for `R0`–`R4`.
- Detect accidentally dropped OpenSpec scenarios in `custos archive-check`.

**Non-Goals:**
- Pluggable non-Python documentation example runners (YAML, shell) — deferred to a dedicated extensibility change.
- Requirement-to-test traceability matrices and consumer-defined acceptance profiles — deferred to a dedicated extensibility change.
- Automatic execution of `R4` dual-run subprocesses inside `custos accept` — `custos accept` verifies an explicit SHA-bound `dual_run` receipt (which CI or a harness script emits after running the previous trusted version).

## Decisions

### 1. Stage execution model (`local` | `stand` | `all`)
- **Decision**:
  - `--stage local`: runs shared checks (`evidence`, frozen tests, `review`) + local test runner (`pytest`/`unittest`) + frozen JUnit execution check.
  - `--stage stand`: runs shared checks (`evidence`, frozen tests, `review`) + `stand_commands` (skips local test runner).
  - `--stage all`: runs shared checks once, then local test runner (with JUnit frozen check), then `stand_commands`, reporting `checks.local` and `checks.stand` independently.
- **Rationale**: Solves both workflows cleanly — users who want a single combined command use `--stage all`, while CI pipelines with separate local and stand jobs can run `--stage local` and `--stage stand` independently without duplicating local test runtime or masking stand results behind a local failure.
- **Alternative considered**: Keeping `--stage stand` running local tests and adding `--skip-local`. Rejected because `--stage stand` running local tests violates least surprise and forces extra flags in CI.

### 2. Skill drift separation (`content_drift` vs. `version_drift`)
- **Decision**:
  - `inspect_skills_status()` returns `content_drift: bool`, `version_drift: bool`, and preserves `drift: bool` as an alias for `content_drift` (so missing/modified `SKILL.md` files still fail with `skills.drift_detected` and exit code `1`).
  - When all 8 `SKILL.md` hashes match bundled skills but `installed_version != __version__`, `status` is `"version_behind"`, `content_drift` is `False`, `version_drift` is `True`, and `custos doctor` / `custos skills status` exit `0`.
  - `custos skills sync` only writes files whose content changed (and skips rewriting `.custos-skills-manifest.json` when content hashes match unless `--force` is passed).
- **Rationale**: Eliminates noisy manifest-only commits on patch upgrades while strictly enforcing content integrity.

### 3. SHA-bound receipts and `custos accept`
- **Decision**:
  - `custos verify ... --write-receipt PATH` and `custos mutate ... --write-receipt PATH` write a compact JSON receipt containing `schema_version: 1`, `kind` (`"verify"` or `"mutate"`), `stage` (for `verify`), `base_sha`, `head_sha`, `effective_tier` (for `verify`), `status` (`"pass"` / `"fail"`), `exit_code`, and `checks`.
  - `custos accept [change] --base BASE [--head HEAD] [--frozen PLAN] [--review review.json] [--receipt PATH ...]` (repeatable `--receipt`, plus optional `--receipt-dir DIR` scanning `*.json`):
    - Requires clean Git checkout and valid `BASE -> HEAD` ancestry.
    - Resolves effective tier (`R0`–`R4`) and validates `PLAN` freeze for `R2+` and `review.json` for `R3+`.
    - Checks required passing receipts bound to exact `base_sha` and `head_sha`:
      - `R0`: clean checkout + no downgrade (or passing `verify` receipt).
      - `R1`–`R2`: passing `verify` receipt covering `local` (from `stage: "local"` or `stage: "all"`).
      - `R3`: passing `local` + `stand` (either separate receipts or a single `stage: "all"` receipt) + passing `mutate` receipt + valid `review.json`.
      - `R4`: `R3` obligations + passing `dual_run` receipt (`kind: "dual_run"`, `base_sha`, `head_sha`, `status: "pass"`).
- **Rationale**: Keeps `custos` stateless (no database), works seamlessly across local and CI jobs, and gives every consumer a single tamper-evident `accepted: true|false` verdict.

### 4. Delta scenario preservation in `archive-check`
- **Decision**: Parse `specs/**/spec.md` inside the archived change using a lightweight deterministic line parser (no external markdown library): collect all `#### Scenario: <name>` headings appearing under `## ADDED Requirements` or `## MODIFIED Requirements`, then verify each exact scenario heading exists in `openspec/specs/<capability>/spec.md`. Report any missing capability spec or missing scenario heading with `archive.scenario_lost`.
- **Rationale**: Catches silent scenario loss during manual or automated OpenSpec sync with zero new dependencies.

## Risks / Trade-offs

- [Changing `--stage stand` to skip local tests may surprise callers expecting `--stage stand` to imply local tests] → Document clearly in `README.md`, release notes, and OpenSpec; provide `--stage all` for combined execution and update existing `test_verify_stand_stage_runs_configured_stand_commands` to cover both `stand` and `all`.
- [Unsigned JSON receipts could be forged locally if stored in an untrusted path] → Receipts are strictly bound to exact `base_sha` and `head_sha` and are intended to be generated in CI/protected stages alongside SHA-bound independent review (`R3+`); `custos accept` always re-verifies Git ancestry, risk floor, and frozen `PLAN` directly from Git objects.
