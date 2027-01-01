---
name: change-workflow
description: Execute risk-tiered OpenSpec changes from BASE through frozen PLAN to verified HEAD.
---

# Change Workflow

Guide a disciplined, risk-tiered `BASE -> PLAN -> HEAD` workflow using `custos` so verification depth matches change risk (`R0`–`R4`).

## Risk tiers

| Tier | Scope | Required workflow |
|---|---|---|
| `R0` | Docs, comments, formatting | Clean diff + `custos hygiene` |
| `R1` | Small local fix or safe refactor | `custos evidence --base BASE` + tests + `custos hygiene` |
| `R2` | Feature, API, parser, rule | OpenSpec delta + frozen `PLAN` tests + `custos verify` |
| `R3` | Storage, locking, concurrency, auth | `R2` + SHA-bound `review.json` + targeted `custos mutate` |
| `R4` | Harness, CI, gate/validator code | `R3` + Stage-0 temp-repo self-tests + dual-version run |

## Procedure

1. **Check environment and baseline**:
   ```console
   custos doctor
   ```
   Record the clean starting commit as `BASE`.
2. **Determine risk floor**:
   ```console
   custos tier --base BASE
   ```
   Escalation above the floor is allowed; downgrading below the floor is rejected (`risk.downgrade_forbidden`).
3. **Freeze expectations (`R2+`)**:
   - Write independent positive and negative tests before implementation code.
   - Commit the tests cleanly (`PLAN`) and record the AST freeze:
     ```console
     custos plan <change> --base BASE --profile <pure|io|storage|optimizer|cli>
     ```
   - Commit the generated `acceptance.yaml`.
4. **Implement and append counterexamples**:
   - Implement the change cleanly. Adding new `test_*` functions after `PLAN` is allowed; never delete or weaken a frozen test (`plan.frozen_test_modified`).
5. **Verify on a clean checkout**:
   - For `R3+`, obtain an independent SHA-bound `review.json` matching `base_sha`, `reviewed_sha` (`HEAD`), and `"verdict": "pass"`.
   - Run the gate:
     ```console
     custos verify <change> --base BASE --frozen PLAN [--review review.json]
     ```
6. **Verify archive readiness** (when archiving):
   ```console
   custos archive-check <archived> --base BASE --frozen PLAN
   ```

## Exit criteria

- Working tree is clean, `custos verify` exits `0`, and `custos hygiene` exits `0`.
