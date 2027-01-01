# Design

## Context

See `proposal.md` for motivation. Currently `src/custos/gate.py` (1,783 lines) contains runtime provenance, doctor/tier checks, plan creation, frozen test AST verification, JUnit XML parsing, test/stand execution, SHA-bound review verification, stage receipt aggregation (`accept`), and OpenSpec archive verification. All six commands live in a single `R4` file. Meanwhile, `custos accept` enforces a `kind: "dual_run"` receipt at `R4` without a built-in producer.

## Goals / Non-Goals

**Goals:**
- Split `src/custos/gate.py` into small, focused internal modules separated along the four verification operations (`Planning`, `Execution`, `Evidence/Receipts`, `Acceptance`) plus external tool adapters (`_adapters/`).
- Preserve 100% backward compatibility for all public `custos.gate` Python exports (`run_doctor`, `run_tier`, `run_plan`, `run_verify`, `run_accept`, `run_archive_check`) and all CLI flags, exit codes, and JSON payloads.
- Fix editable provenance in `custos doctor` so `git_sha` and `dirty` are collected independently.
- Implement `custos dual-run` (`run_dual_run`) to run trusted vs candidate commands against a clean Git revision and emit SHA-bound `kind: "dual_run"` receipts with version metadata, per-scenario outcomes, and explicit `--allow-diff` justifications.

**Non-Goals:**
- `acceptance.yaml` `schema_version: 2`, OpenSpec traceability, parameterized instance freezing, and applicability matrices (deferred to Wave 2).
- Custom acceptance profiles and pluggable documentation example handlers (deferred to Wave 3).
- Cryptographic signing of JSON receipts (trust boundary remains Git objects for `PLAN` + SHA-bound receipts).

## Decisions

### 1. Internal Package Layout with Thin `gate.py` Facade
- **Choice**: Create `src/custos/_verification/` (`provenance.py`, `planning.py`, `execution.py`, `receipts.py`, `acceptance.py`, `archive.py`, `dual_run.py`) and `src/custos/_adapters/` (`pytest.py`, `unittest.py`, `openspec.py`). Keep `src/custos/gate.py` as a public facade re-exporting all `run_*` functions.
- **Rationale**: Leading underscores signal internal implementation modules while preserving a clean, stable public import surface (`from custos.gate import run_verify`). Splitting `_adapters/` away from `_verification/` prepares directly for Wave 2 (`--collect-only` pytest adapter and OpenSpec traceability parser).
- **Alternatives considered**: Moving commands directly into `cli.py` (rejected: couples CLI parsing with domain logic) or breaking `custos.gate` imports (rejected: unnecessary breaking change).

### 2. Independent Provenance Queries in `_verification/provenance.py`
- **Choice**: Wrap `git rev-parse --short=12 HEAD` and `git status --porcelain` in separate `try/except` blocks inside `_inspect_custos_runtime()`.
- **Rationale**: In sandboxed or restricted environments, `git rev-parse` often succeeds when `git status` fails with `fatal: this operation must be run in a work tree`. Isolating the two calls ensures `git_sha` is preserved whenever available.

### 3. `custos dual-run` Command Contract and Asymmetric Diff Justification
- **Choice**:
  - CLI: `custos dual-run --base BASE [--head HEAD] --trusted-cmd CMD --candidate-cmd CMD [--scenario ARGS]... [--allow-diff SPEC]... [--write-receipt PATH]`
  - `--trusted-cmd` and `--candidate-cmd` accept a command string (parsed via `shlex.split` with `posix=True` on POSIX and safe Windows splitting) that invokes the respective `custos` CLI (e.g., `uvx --from custos-legis==0.2.2 custos` or `python -m custos`).
  - Each `--scenario` specifies the subcommand arguments appended to both CLIs (repeatable; defaults to `["doctor"]` when omitted, or e.g. `verify --base BASE --head HEAD --plan acceptance.yaml`).
  - Both commands run in the same clean checkout; `dual-run` parses each JSON stdout payload (extracting `exit_code` and sorted error codes) and also queries `--version` (best-effort) to record `trusted_version` and `candidate_version`.
  - `--allow-diff "<id_or_error_code>:<reason>"` allows an explicit, reviewable divergence (for example, when fixing a bug where the candidate rejects a scenario that the trusted version erroneously accepted). Unjustified differences fail with exit code `1` and `dual_run.unexpected_diff`.
  - `--write-receipt PATH` writes a SHA-bound JSON receipt (`schema_version: 1`, `kind: "dual_run"`, `base_sha`, `head_sha`, `status`, `exit_code`, `trusted_version`, `candidate_version`, `scenarios`) accepted directly by `custos accept`.
- **Alternatives considered**: Hardcoding a `uvx` invocation inside `custos` (rejected: breaks offline/sandboxed environments and adds implicit network dependency). Requiring strict equality with no `--allow-diff` (rejected: blocks legitimate bug-fix releases where candidate fixes a false-pass bug in trusted).

### 4. Risk Floor Continuity
- **Choice**: Add `"src/custos/_verification/**" = "R4"` and `"src/custos/_adapters/**" = "R3"` to `[tool.custos.risk_floor]` in `pyproject.toml`, keeping `"src/custos/gate.py" = "R4"`.
- **Rationale**: Ensures moving code out of `gate.py` cannot silently lower its risk floor.

## Risks / Trade-offs

- **[Risk] Subtle behavior drift during `gate.py` extraction** → Mitigation: Freeze CLI and Python API parity tests before moving code; run all 59+ existing tests plus `custos dual-run` comparing `0.2.2` against the refactored candidate.
- **[Risk] Circular imports between `_verification` submodules** → Mitigation: Strict layering (`_adapters` → `_verification/provenance`, `receipts`, `planning`, `execution`, `acceptance`, `archive`, `dual_run` → `gate.py` → `cli.py`).
- **[Risk] Windows quoting in `--trusted-cmd` / `--candidate-cmd`** → Mitigation: Use `shlex.split(cmd, posix=(os.name != "nt"))` with surrounding quote stripping, and test with `sys.executable -m custos` on both Windows and Linux CI.
