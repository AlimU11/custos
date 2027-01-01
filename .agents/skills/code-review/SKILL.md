---
name: code-review
description: Conduct an independent, evidence-driven code review and emit a SHA-bound review verdict for R3+ changes.
---

# Code Review

Perform a thorough, independent review of `BASE..HEAD` focusing on correctness, invariants, test integrity, and risk-tier compliance.

## When to use

- Reviewing any `R2` pull request or change before merge.
- Required independent review for `R3` and `R4` changes to generate a SHA-bound `review.json`.

## Procedure

1. **Verify clean revision range and tier**:
   ```console
   custos tier --base BASE
   custos evidence --base BASE
   ```
   Inspect `git diff BASE..HEAD` directly. Reject any review against a dirty working tree.
2. **Audit correctness and edge cases**:
   - Check error handling, resource cleanup, subprocess isolation, and platform portability.
   - Verify no undeclared runtime dependencies were introduced into core modules.
   - Confirm CLI commands emit compact deterministic JSON and adhere to exit codes `0`/`1`/`2`.
3. **Audit tests and mutations**:
   - Confirm tests assert real behavior rather than tautologies or mocks.
   - For `R3+`, verify mutation counterexamples classify strictly as `KILLED`:
     ```console
     custos mutate
     ```
4. **Audit hygiene**:
   ```console
   custos hygiene
   ```
   Verify NumPy docstrings, leak patterns, wheel isolation, and documentation examples.
5. **Emit SHA-bound verdict (`R3+`)**:
   Write `review.json` bound to the exact verified commit SHAs:
   ```json
   {
     "base_sha": "<40-char BASE SHA>",
     "reviewed_sha": "<40-char HEAD SHA>",
     "verdict": "pass",
     "summary": "Independent review verified invariants, evidence, and hygiene."
   }
   ```
   If any commit is added after review, `custos verify` will reject the stale `reviewed_sha` (`review.sha_mismatch`) and require re-review.

## Exit criteria

- All blocking correctness, security, and evidence findings are resolved.
- For `R3+`, `review.json` binds exact `base_sha` and `reviewed_sha` with `"verdict": "pass"`.
