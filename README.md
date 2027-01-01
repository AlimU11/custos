# custos

*Quis custodiet ipsos custodes?* — **Trust the evidence. Verify the change.**

`custos` provides **risk-based acceptance gates for AI-generated code**: freeze expectations before implementation, detect weakened test evidence via non-importing AST diffs, and verify that every required obligation passed for the exact Git revision.

```diff
- assert calculate_total(items) == 1250
+ assert calculate_total(items) >= 0
```

Same test count, same assertion count, same line coverage — `custos evidence` and `custos verify` flag the weakened assertion body directly from Git objects without importing candidate code.

## Core principles

- **Risk-tiered gates (`R0`–`R4`)**: match verification depth to change risk via path-based floors in `pyproject.toml`. Escalation is allowed; downgrading below the path floor is rejected.
- **Append-only frozen expectations (`R2+`)**: freeze independent expectations and contract tests at a `PLAN` commit before implementation. Adding new counterexamples during implementation is allowed; deleting or weakening frozen tests is blocked.
- **Non-importing AST evidence review**: inspect `BASE..HEAD` test changes directly from Git objects without importing candidate code, flagging removed assertions, suppressions (`skip`/`xfail`), test doubles, and modified assertion bodies.
- **4-state semantic mutation oracle (`R3+`)**: classify targeted invariant counterexamples as `KILLED`, `SURVIVED`, `INVALID`, or `INCONCLUSIVE`.
- **Lean core, opt-in adapters**: Python 3.12+ and `pyyaml` only; optional subprocess integration for `pytest`, `unittest`, `openspec`, and `tach`.
- **Bundled role skills**: 8 concise, tool-agnostic `SKILL.md` roles synced into consumer repositories via `custos skills sync`.

## Risk tiers

| Tier | Typical scope | Required gates |
|---|---|---|
| `R0` | Documentation, formatting | `hygiene`, clean diff |
| `R1` | Minor local CLI / diagnostic / safe refactor | `evidence`, targeted tests, `hygiene` |
| `R2` | Product feature, API, parser, built-in rule | OpenSpec delta, profiled `acceptance.yaml`, append-only `PLAN` freeze, `evidence`, tests |
| `R3` | Storage, migrations, locking, concurrency, optimizer, auth | `R2` + SHA-bound independent review verdict (`review.json`) + integration stage + targeted `mutate` |
| `R4` | Harness config, CI, gate/validator changes | `R3` + dual-run with previous trusted version + negative self-test fixtures |

## Installation

```console
uv tool install custos-legis
# or: pip install custos-legis
```

The distribution is published on PyPI as `custos-legis`; the CLI command (`custos`), Python module (`import custos`), and configuration table (`[tool.custos]`) remain `custos`.

## CLI overview

```console
custos doctor
custos tier --base BASE
custos plan <change> --base BASE [--allow-empty-reason "..."] [--freeze-instances] [--schema-version 1|2]
custos verify [change] --base BASE [--frozen PLAN] [--stage local|stand|all] [--review review.json] [--runner-python PATH] [--write-receipt PATH]
custos accept [change] --base BASE [--frozen PLAN] [--review review.json] [--receipt PATH ...] [--receipt-dir DIR]
custos dual-run --base BASE --trusted-cmd CMD --candidate-cmd CMD [--scenario ARGS ...] [--allow-diff KEY:REASON ...] [--write-receipt PATH]
custos archive-check <archived> --base BASE [--frozen PLAN]
custos evidence --base BASE [--retire-review retire.json] [--plan acceptance.yaml]
custos hygiene [--docs] [--leaks] [--wheel] [--examples] [--imports]
custos mutate [--base BASE] [--suite NAME] [--write-receipt PATH]
custos skills sync [--target .agents/skills] [--force]
```

## Configuration (`pyproject.toml`)

```toml
[tool.custos]
runner = "pytest" # or "unittest"
runner_python = ".venv/bin/python" # optional; auto-detects project .venv when omitted
openspec = true
profiles_dir = ".custos/profiles" # optional; consumer-defined profiles extending built-ins
stand_commands = [
  ["{python}", "-m", "pytest", "-m", "integration"],
]

[tool.custos.risk_floor]
"README.md" = "R0"
"src/**" = "R2"
"pyproject.toml" = "R4"

[tool.custos.hygiene]
docstrings = "numpy"
wheel_import_check = true
# wheel_packages = ["packages/pkg-a", "packages/pkg-b"] # optional; auto-discovers uv workspace members
docs_examples = ["README.md"]

# Optional pluggable handlers for non-Python Markdown fenced blocks (supports custos:mode=...)
# [[tool.custos.hygiene.example_handlers]]
# language = "yaml"
# command = ["{python}", "-m", "tools.verify_example", "--mode", "{mode}", "{example}"]
# modes = ["validate", "compile", "execute", "expect_error"]
# default_mode = "validate"
```

## Quick Python example

```python
from custos.config import CustosConfig, resolve_effective_tier

cfg = CustosConfig(risk_floor=(("docs/**", "R0"), ("src/gate.py", "R4")))
effective, floor, _ = resolve_effective_tier(["docs/intro.md"], cfg, declared="R1")
assert floor == "R0" and effective == "R1"
```

## Stage receipts and `R4` `dual_run` schema

`custos verify --write-receipt PATH`, `custos mutate --write-receipt PATH`, and `custos dual-run --write-receipt PATH` emit SHA-bound JSON receipts consumed by `custos accept`. For `R4` changes, `custos dual-run` runs a trusted reference CLI and a candidate CLI against the same clean revision and control scenarios (justifying expected bug-fix differences via `--allow-diff "<error_code_or_scenario>:<reason>"`) and writes a `dual_run` receipt:

```json
{
  "schema_version": 1,
  "kind": "dual_run",
  "base_sha": "<BASE commit SHA>",
  "head_sha": "<HEAD commit SHA>",
  "status": "pass",
  "exit_code": 0,
  "trusted_version": "0.2.2",
  "candidate_version": "0.3.0",
  "scenarios": []
}
```

Receipts are unsigned JSON reports bound to exact `base_sha`/`head_sha` pairs and intended to be produced in CI or isolated verification stages; `custos accept` always re-verifies Git ancestry, risk floors, and frozen `PLAN` tests directly from Git objects.

## Status

Release `v0.3.0` (`custos-legis`). All v0.3 capabilities — modular `_verification`/`_contracts`/`_adapters` internals, native `custos dual-run`, `acceptance.yaml` `schema_version: 2` with parameterized `frozen_instances` and 7-state applicability matrices, monotonic consumer-defined acceptance profiles, and pluggable Markdown example handlers — are implemented and specified under `openspec/specs/`.

> **Note on pytest frozen-test granularity (`schema_version: 1` vs `2`):** `schema_version: 1` verifies full module path, class name, and test function identity (`tests/pkg/test_mod.py::test_fn`) so identically named tests in different modules never collide. Opt-in `schema_version: 2` (`custos plan --freeze-instances` or `[tool.custos].freeze_instances = true`) additionally freezes concrete parameterized pytest nodeids (including dynamic `pytest_generate_tests` instances) and supports OpenSpec `Requirement -> Scenario -> Applicability` matrices with 7-state evidence classification (`PASSED`, `FAILED`, `SKIPPED`, `NOT_COLLECTED`, `ENV_ERROR`, `UNSUPPORTED`, `NOT_APPLICABLE`).

## License

Apache-2.0. See [LICENSE](LICENSE).
