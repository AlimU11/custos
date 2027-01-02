# Design: v05-explain-and-init

## 1. `custos explain`

Create `src/custos/_verification/explain.py` exposing `run_explain(...) -> CommandResult` and `format_explain_text(result: CommandResult) -> str`.

- `run_explain` invokes `run_accept(...)` with the exact same Git-trusted parameters (`base`, `head`, `frozen`, `change`, `review_path`, `declared_tier`, `receipt_paths`, `receipt_dir`, `require_attestation`, `attestation_key_env`, `enforce_independent_review`).
- If `run_accept` returns `EXIT_ERROR` (`2`), `run_explain` preserves the tool error result (with `command="explain"`).
- Otherwise, `run_explain` builds structured sections from `accept_result.data` and `accept_result.errors`:
  - `risk`: `floor_tier`, `effective_tier`, `status`.
  - `frozen_plan`: `test_definitions`, `dependency_hashes`, `fixture_bindings` (listing `expected` -> `observed` for any `plan.frozen_dependency_rebound`), `status`.
  - `obligations`: ordered list of `{obligation, status: "PASS"|"WAIT"|"FAIL", hint}`.
  - `review`: `status`, `verdict`, `errors`.
  - `attestation`: `required`, `status`, `errors`.
  - `next_actions`: deduplicated ordered list of actionable strings derived from failing sections and missing obligations.
- `cli.py` prints compact JSON by default (`--format json`) and `format_explain_text(result)` when `--format text` is selected.

## 2. `custos init`

Expose `run_init(repo_root, *, profile="pure", openspec=False, sync_skills=False, force=False) -> CommandResult` in `src/custos/_verification/explain.py` (re-exported via `custos.gate`):

- Checks whether `pyproject.toml` exists and whether `[tool.custos]` is already present.
- If `[tool.custos]` exists and `force` is `False`, leaves `pyproject.toml` untouched (`already_configured: True`, `pyproject_updated: False`).
- Otherwise appends (or creates `pyproject.toml` with) a minimal valid `[tool.custos]` + `[tool.custos.risk_floor]` block.
- When `openspec=True`, ensures `openspec/specs` and `openspec/changes` exist.
- When `sync_skills=True`, invokes `sync_skills_to_repo(repo_root, force=force)`.
