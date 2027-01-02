# Design: Wave 1 — Frozen Dependency Drift & Optional PLAN RED-Phase Verification

## 1. Pure-AST Dependency Discovery (`src/custos/_contracts/dependencies.py`)

- Input: `repo_root`, `plan_sha`, `frozen_inventory` (`rel_path -> {test_name: ...}`), and a source reader callback `read_source(rel_path) -> str | None` (backed by `show_file_at_rev(repo_root, plan_sha, rel_path)`).
- For each `(rel_path, tests)` in `frozen_inventory`:
  1. Parse `rel_path` AST; index all top-level functions (distinguishing `@pytest.fixture` / `@fixture` decorated functions vs regular non-`test_*` helpers).
  2. Discover ancestor `conftest.py` files for `rel_path` (from the test file's directory up to the repo root), parse each via AST, and index `@pytest.fixture` / `@fixture` definitions (handling optional `@pytest.fixture(name="...")`).
  3. For each frozen `test_name`:
     - **Local helpers**: walk `ast.Call` inside the test AST; for any `ast.Name(id=fn)` matching a non-`test_*` function in the same module, record `{kind: "helper", body_hash: ast_digest(fn_node)}` and recurse transitively within the module (with a visited set).
     - **Fixtures**: inspect all function parameter names of the test (excluding `self`/`cls`); resolve each against fixtures in the same module first, then nearest ancestor `conftest.py`. Record `{kind: "fixture", body_hash: ast_digest(fix_node)}` and recurse on that fixture's own parameters (fixture-to-fixture dependencies) and local helper calls.
- Output format in `acceptance.yaml` (`schema_version: 2`, added to `_PROTECTED_ACCEPTANCE_KEYS`):
  ```yaml
  frozen_dependencies:
    tests/conftest.py:
      reference_value:
        kind: fixture
        body_hash: "<sha256>"
    tests/test_calc.py:
      _expected_score:
        kind: helper
        body_hash: "<sha256>"
  ```
- Verification at `HEAD` (`check_frozen_dependencies`):
  - For each `(dep_path, symbols)` in `frozen_dependencies`, read `dep_path` at `head_sha`, parse AST, and verify every frozen symbol still exists with an identical `body_hash`. Any deletion or modification emits `plan.frozen_dependency_modified`.

## 2. Optional `PLAN` RED-Phase Verification (`src/custos/_verification/planning.py`)

- CLI flags on `custos plan`:
  - `--verify-red` (boolean flag, default `False`)
  - `--change-type` (`choices=("bugfix", "feature", "refactor")`, default `"bugfix"`)
- Non-destructive execution against `BASE`:
  1. Create a `TemporaryDirectory` sandbox.
  2. Export `BASE` tree via `git archive --format=tar <base_sha>` extracted into the sandbox (pure stdlib `tarfile`, zero mutation of the active checkout).
  3. Overlay every frozen test file in `frozen_inventory` (plus any `conftest.py` changed in `BASE..PLAN`) from `plan_sha` using `show_file_at_rev`.
  4. Execute `pytest` via the resolved `runner_python` targeting the overlaid frozen test files with `--junitxml`.
  5. Classify each frozen test from JUnit outcomes:
     - `failed` → `"RED"` (including `ImportError`/`ModuleNotFoundError`/`AttributeError` on missing target API for `feature` changes; collection failure on `SyntaxError` classifies as `"INVALID"`).
     - `passed` → `"GREEN"`
     - `skipped` → `"INCONCLUSIVE"`
     - Missing JUnit / syntax error / collection error (except `ImportError`/`ModuleNotFoundError` for `feature` changes) → `"INVALID"`.
- Enforcement:
  - `bugfix` / `feature`: any `"GREEN"` → `plan.red_phase_not_red` (exit `1`); any `"INVALID"` or `"INCONCLUSIVE"` → `plan.red_phase_invalid` (exit `1`).
  - `refactor`: `"GREEN"` and `"RED"` pass; any `"INVALID"` or `"INCONCLUSIVE"` → `plan.red_phase_invalid` (exit `1`).
- Record `red_phase: {"change_type": change_type, "results": {...}}` in `acceptance.yaml` (and add `"red_phase"` and `"frozen_dependencies"` to `_PROTECTED_ACCEPTANCE_KEYS`).
