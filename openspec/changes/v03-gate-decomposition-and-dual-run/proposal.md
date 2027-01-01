# Proposal

## Why

`src/custos/gate.py` has grown to 1,783 lines containing six CLI commands under a single `R4` risk floor, making upcoming `v0.3.0` additions (obligations, traceability, applicability matrices, and extensible profiles) hard to evolve safely. At the same time, `R4` acceptance currently requires a `kind: "dual_run"` receipt without providing a native CLI producer, and `custos doctor` loses editable `git_sha` provenance whenever `git status --porcelain` fails in restricted environments.

## What Changes

- Decompose `src/custos/gate.py` into cohesive internal modules under `src/custos/_verification/` and `src/custos/_adapters/`, keeping `src/custos/gate.py` as a backward-compatible public facade re-exporting all existing `run_*` functions with zero behavioral regressions.
- Fix editable CLI provenance inspection in `custos doctor` so `git_sha` (`git rev-parse --short=12 HEAD`) and `dirty` (`git status --porcelain`) are queried independently and a failure in one does not discard the other.
- Add a native `custos dual-run` CLI command and `run_dual_run` Python API that executes a trusted `custos` command and a candidate `custos` command against the same clean revision and control scenarios, compares exit codes and error codes with support for explicit `--allow-diff` justifications, and emits a SHA-bound `kind: "dual_run"` receipt consumable by `custos accept` at `R4`.
- Update `[tool.custos.risk_floor]` in `pyproject.toml` so `src/custos/_verification/**` retains the `R4` risk floor alongside `src/custos/gate.py`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `risk-gated-verification`: Add native `custos dual-run` receipt production for `R4` self-verification (comparing trusted vs candidate CLI outcomes with explicit allowed-diff justifications) and independent `git_sha`/`dirty` provenance reporting in `custos doctor`.

## Impact

- **Code**: `src/custos/gate.py` (converted to thin facade), new internal packages `src/custos/_verification/` and `src/custos/_adapters/`, `src/custos/cli.py` (new `dual-run` subcommand), `pyproject.toml` (`risk_floor` rules), `README.md` (CLI documentation for `dual-run`).
- **APIs**: Fully backward-compatible; `custos.gate` preserves all existing `run_*` exports and adds `run_dual_run`.
- **Dependencies**: None added (`pyyaml` + Python 3.12+ stdlib only).
- **Risk Tier**: `R4` (modifies verification gate internals; verified via frozen parity tests and `custos dual-run` against `v0.2.2`).
