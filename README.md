# custos

*Quis custodiet ipsos custodes?*

`custos` is a lightweight, risk-tiered verification harness and portable role skill pack for spec-driven AI software engineering.

It keeps verification deterministic, token-efficient, and tamper-evident without introducing heavy databases or unnecessary ceremony on small changes.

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

## CLI overview (planned v0.1)

```console
custos doctor
custos tier --base BASE
custos plan <change> --base BASE
custos verify [change] --base BASE [--frozen PLAN] [--stage local|stand] [--review review.json]
custos archive-check <archived> --base BASE [--frozen PLAN]
custos evidence --base BASE
custos hygiene [--docs] [--leaks] [--wheel] [--examples] [--imports]
custos mutate [--suite NAME]
custos skills sync [--target .agents/skills]
```

## Status

Pre-alpha (`0.1.0.dev0`). See `openspec/changes/bootstrap-custos-v01/` for the active v0.1 specification and plan.

## License

Apache-2.0. See [LICENSE](LICENSE).
