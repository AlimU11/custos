# Design: custos v0.1

## Architecture

`custos` is a single Python package (`src/custos/`) with a single CLI entrypoint (`custos`) and zero heavy runtime dependencies (`pyyaml` + Python 3.12+ stdlib).

```text
custos CLI (cli.py)
  |
  +--> config.py     [tool.custos] loader + path-floor resolver
  +--> gate.py       OpenSpec BASE->PLAN->HEAD, R0-R4, append-only freeze, review.json
  +--> evidence.py   Git-object AST anti-tamper + assert-body diff (pytest/unittest)
  +--> mutations.py  4-state semantic counterexample oracle
  +--> hygiene.py    NumPy docstrings AST, leak scan, isolated wheel, docs examples, tach
  `--> skills.py     Bundled SKILL.md sync and drift check
```

## Key Decisions

### 1. Path-Floor Risk Tiers (`R0`–`R4`)
- Minimum tier is computed deterministically from `git diff --name-only BASE HEAD` against `[tool.custos.risk_floor]` glob patterns.
- Unmatched files default to a configurable `default_tier` (default `R2`).
- Declared tier must satisfy `declared >= floor`; downgrading exits with code `1` and error code `risk.downgrade_forbidden`.

### 2. Append-Only Frozen Tests (`R2+`)
- `custos plan <change> --base BASE` records the `PLAN` SHA and an AST fingerprint of each `test_*` function in the frozen test files.
- During `custos verify`, adding new `test_*` functions or new test files in `PLAN..HEAD` is allowed without re-planning.
- Deleting a frozen `test_*`, changing its normalized AST body, or introducing `skip`/`xfail` fails verification with `plan.frozen_test_modified`.

### 3. Compact Deterministic JSON Output
- Every command outputs compact JSON to stdout by default (`--format text` optional for interactive human reading).
- Exit codes are uniform across all subcommands:
  - `0`: passed
  - `1`: policy/verification failure or review required
  - `2`: invalid arguments, dirty working tree, unknown SHA, or missing external tool

### 4. Non-Importing AST Evidence Review
- `evidence.py` reads file contents via `git show <sha>:<path>` and parses them with `ast.parse`.
- Tracks test methods, assertion counts, assertion body hashes (catching semantic weakening inside unchanged assertion counts), suppressions (`skip`, `skipIf`, `skipUnless`, `xfail`, `expectedFailure`), and test doubles (`Mock`, `MagicMock`, `AsyncMock`, `patch`, `monkeypatch`).
- Works both for `pytest` (`assert ...`, `@pytest.mark.skip/xfail`) and `unittest` (`self.assert*`, `@unittest.skip`).

### 5. Bundled Role Skill Pack
- Skills live at `skills/<name>/SKILL.md` in the repository root and are packaged into the wheel.
- `custos skills sync --target .agents/skills` writes managed skills with a lightweight version manifest so consumer-owned skills in the same directory are never overwritten or deleted.
- `custos doctor` reports if synced skills are missing or out of date relative to the installed `custos` version.

### 6. Stage-0 Self-Verification (`R4`)
- `tests/` builds isolated temporary Git repositories to test every positive and negative gate condition: parent OpenSpec root rejection, risk downgrade rejection, frozen test weakening, assertion-body weakening, dirty tree rejection, and stale `review.json` SHA rejection.
