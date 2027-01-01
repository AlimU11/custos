---
name: systematic-debugging
description: Isolate root causes with minimal reproducible counterexamples before modifying implementation code.
---

# Systematic Debugging

Diagnose failures methodically using minimal counterexamples and strict evidence preservation instead of speculative edits.

## When to use

- A test, `custos verify`, `custos evidence`, or `custos mutate` check fails unexpectedly.
- A bug report or regression needs a verified root cause and regression test.

## Core rules

- **Never weaken existing tests** to make a failing check pass (`custos evidence` and frozen-test checks will flag modified assertions, suppressions, or added mocks).
- **Reproduce first**: capture the failure in a minimal, deterministic test before editing production code.
- **Change one variable at a time**: avoid bundling unrelated refactors into a bug fix.

## Procedure

1. **Inspect exact failure signals**:
   - Read the full JSON output and error codes from the failing command (`custos verify`, `custos evidence`, `custos hygiene`, or test runner).
   - Distinguish exit code `1` (policy/test failure) from exit code `2` (dirty checkout, invalid config, missing tool).
2. **Isolate a minimal counterexample**:
   - Reduce inputs to the smallest reproducing unit test or temporary Git fixture.
   - Confirm the new test fails on the current code for the exact expected reason.
3. **Trace root cause**:
   - Follow data flow from inputs to the first point where an invariant breaks.
   - Check boundary conditions: path normalization (`/` vs `\`), clean vs dirty checkout side effects (e.g. `__pycache__`), empty inputs, and AST node edge cases.
4. **Apply minimal fix and verify**:
   - Fix the root cause cleanly without altering frozen `PLAN` tests.
   - Re-run targeted tests, full test suite, and:
     ```console
     custos evidence --base BASE
     custos hygiene
     ```
   - For `R3+` invariant bugs, add a targeted counterexample to the mutation suite and verify:
     ```console
     custos mutate
     ```

## Exit criteria

- Root cause is explicitly identified and documented in the commit or report.
- A minimal regression test fails before the fix and passes after the fix.
- No frozen tests were deleted, weakened, or suppressed.
