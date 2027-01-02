# custos

*Quis custodiet ipsos custodes?*

`custos` is a risk-tiered verification harness and acceptance gate for spec-driven AI software engineering. It freezes expectations before implementation, detects weakened test evidence via non-importing AST diffs, and verifies that every required obligation passed for the exact Git revision.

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
custos init [--profile pure|cli|io|storage|optimizer] [--openspec] [--sync-skills] [--force]
custos doctor
custos tier --base BASE
custos plan <change> --base BASE [--allow-empty-reason "..."] [--freeze-instances] [--freeze-dependencies] [--verify-red --change-type bugfix|feature|refactor] [--schema-version 1|2]
custos verify [change] --base BASE [--frozen PLAN] [--stage local|stand|all] [--review review.json] [--runner-python PATH] [--write-receipt PATH] [--attestation-key-env VAR]
custos attest <receipt> [--output PATH] [--base BASE] [--head HEAD] [--attestation-key-env VAR]
custos accept [change] --base BASE [--frozen PLAN] [--review review.json] [--receipt PATH ...] [--receipt-dir DIR] [--require-attestation] [--enforce-independent-review]
custos explain [change] --base BASE [--frozen PLAN] [--review review.json] [--receipt PATH ...] [--receipt-dir DIR] [--require-attestation] [--format json|text]
custos validate <path> [--kind auto|acceptance|profile|review|receipt|scenarios]
custos dual-run --base BASE --trusted-cmd CMD --candidate-cmd CMD [--scenario ARGS ...] [--scenarios-file PATH] [--allow-diff KEY:REASON ...] [--write-receipt PATH]
custos archive-check <archived> --base BASE [--frozen PLAN]
custos evidence --base BASE [--retire-review retire.json] [--plan acceptance.yaml]
custos hygiene [--docs] [--leaks] [--wheel] [--examples] [--imports] [--write-receipt PATH] [--base BASE]
custos mutate [--base BASE] [--suite NAME] [--write-receipt PATH] [--attestation-key-env VAR]
custos skills sync [--target .agents/skills] [--force]
```

## Configuration (`pyproject.toml`)

```toml
[tool.custos]
runner = "pytest" # or "unittest"
runner_python = ".venv/bin/python" # optional; auto-detects project .venv when omitted
openspec = true
profiles_dir = ".custos/profiles" # optional; consumer-defined profiles extending built-ins
# freeze_dependencies = true # optional; AST-hash local test helpers and fixtures at PLAN
# require_attestation = true # optional; require HMAC-SHA256 receipt signatures in accept
# attestation_key_env = "CUSTOS_ATTESTATION_KEY" # default env var for receipt HMAC key
# enforce_reviewer_independence = true # optional; forbid self-approval against BASE..HEAD authors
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

## Stage receipts, two-phase CI attestation, and `R4` `dual_run` schema

`custos verify --write-receipt PATH`, `custos mutate --write-receipt PATH`, `custos dual-run --write-receipt PATH`, and `custos hygiene --write-receipt PATH` emit SHA-bound JSON receipts with embedded `provenance` (`custos_version`, `producer`, optional `ci_run_id`, `actor`, `trust_boundary`) consumed by `custos accept` and `custos explain`. When `CUSTOS_ATTESTATION_KEY` (or `--attestation-key-env`) is set inline during receipt generation, receipts are signed with HMAC-SHA256 and marked `trust_boundary: "inline"`. Every non-Git subprocess spawned by `custos` (`plan`, `verify`, `dual-run`, `hygiene`, `mutate`) strips both `CUSTOS_ATTESTATION_KEY` and any configured custom `attestation_key_env` before launch.

For stronger CI isolation on untrusted pull requests, split candidate execution and receipt signing across two CI jobs so candidate code never runs in an environment that holds `CUSTOS_ATTESTATION_KEY`:

```yaml
jobs:
  verify-untrusted:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - run: custos verify --base origin/main --stage local --write-receipt receipts/verify.json
      - uses: actions/upload-artifact@v4
        with: { name: custos-receipts, path: receipts/ }

  attest-and-accept:
    needs: verify-untrusted
    runs-on: ubuntu-latest
    env:
      CUSTOS_ATTESTATION_KEY: ${{ secrets.CUSTOS_ATTESTATION_KEY }}
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - uses: actions/download-artifact@v4
        with: { name: custos-receipts, path: receipts/ }
      - run: custos attest receipts/verify.json --base origin/main
      - run: custos accept --base origin/main --receipt-dir receipts --require-attestation
```

`custos attest` validates the receipt schema and clean Git checkout revisions, records `provenance.trust_boundary = "isolated_attestation"`, and signs the receipt. Both `custos accept` and `custos explain` emit a `trust_chain` summary (`plan_sha`, `head_sha`, `receipt_producers`, `trust_boundaries`, `reviewer_id`).

For `R4` changes, `custos dual-run` runs a trusted reference CLI and a candidate CLI against the same clean revision and control scenarios (optionally validating independent expectations via `--scenarios-file PATH` and justifying expected bug-fix differences via `--allow-diff "<error_code_or_scenario>:<reason>"`) and writes a `dual_run` receipt:

```json
{
  "schema_version": 1,
  "kind": "dual_run",
  "base_sha": "<BASE commit SHA>",
  "head_sha": "<HEAD commit SHA>",
  "status": "pass",
  "exit_code": 0,
  "trusted_version": "0.4.1",
  "candidate_version": "0.5.0",
  "scenarios": [],
  "provenance": {
    "custos_version": "0.5.0",
    "producer": "ci",
    "trust_boundary": "isolated_attestation"
  }
}
```

In addition to receipt verification, `custos accept` always re-verifies Git ancestry, monotonic risk floors, frozen `PLAN` tests and frozen helper/fixture dependencies directly from Git objects, executable profile obligations declared in `PLAN` `acceptance.yaml`, and (when enabled) reviewer independence against `BASE..HEAD` commit authors.

## Status

Release `v0.5.0` (`custos-legis`). Building on `v0.3` (modular internals, `schema_version: 2`, parameterized `frozen_instances`, 7-state applicability matrices, monotonic consumer profiles, pluggable Markdown example handlers) and `v0.4` (frozen helper/fixture dependencies with nested `conftest.py` rebinding detection, non-destructive RED-phase verification, HMAC-SHA256 receipt attestation, reviewer independence, executable profile obligations, independent `dual-run` oracles), `v0.5.0` adds:

- **Explainable acceptance diagnostics** (`custos explain [--format json|text]`) categorizing risk, frozen plan integrity, obligations, review, attestation, `trust_chain`, and ordered `next_actions`.
- **Idempotent onboarding** (`custos init [--profile ...] [--openspec] [--sync-skills] [--force]`) scaffolding `[tool.custos]` in `pyproject.toml` without overwriting existing settings.
- **Strict zero-dependency contract validation** (`custos validate <path> [--kind auto|acceptance|profile|review|receipt|scenarios]`) rejecting unknown keys, missing fields, and invalid types (`schema.*`) across all five public YAML/JSON formats.
- **Two-phase isolated CI attestation** (`custos attest <receipt>`) with `provenance.trust_boundary` (`"inline"` vs `"isolated_attestation"`), `trust_chain` summaries in `accept` / `explain`, and complete subprocess key stripping across every non-Git subprocess call.

All capabilities are specified under `openspec/specs/`.

> **Note on pytest frozen-test granularity (`schema_version: 1` vs `2`):** `schema_version: 1` verifies full module path, class name, and test function identity (`tests/pkg/test_mod.py::test_fn`) so identically named tests in different modules never collide. Opt-in `schema_version: 2` (`custos plan --freeze-instances` or `[tool.custos].freeze_instances = true`) additionally freezes concrete parameterized pytest nodeids (including dynamic `pytest_generate_tests` instances) and supports OpenSpec `Requirement -> Scenario -> Applicability` matrices with 7-state evidence classification (`PASSED`, `FAILED`, `SKIPPED`, `NOT_COLLECTED`, `ENV_ERROR`, `UNSUPPORTED`, `NOT_APPLICABLE`).

## License

Apache-2.0. See [LICENSE](LICENSE).
