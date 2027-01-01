---
name: api-design
description: Design clear, minimal, typed public APIs and CLI contracts before implementation.
---

# API Design

Design public Python APIs, configuration schemas, and CLI contracts so they are minimal, deterministic, and easy to verify independently.

## When to use

- Designing a new feature, CLI subcommand, configuration table, or public library module (`R2+`).
- Refactoring existing public signatures or error codes.

## Design principles

1. **Small surface area**: expose only cohesive, well-named public functions, dataclasses, and exceptions; prefix internal helpers with `_`.
2. **Explicit invariants**: represent valid states with typed dataclasses and literals; reject invalid inputs early with structured errors (`ConfigError`, exit code `2`).
3. **Deterministic machine contracts**:
   - Emit compact, sorted JSON on stdout by default (`--format text` optional).
   - Maintain uniform exit codes across all CLI commands: `0` (pass), `1` (policy/verification failure), `2` (input/tool/environment error).
4. **Zero hidden side effects**: avoid top-level I/O, implicit network calls, or mutating the working tree during read-only checks.
5. **Documented at the contract**: specify English NumPy docstrings (`Parameters`, `Attributes`, `Returns`, `Raises`) for every public symbol.

## Procedure

1. **Classify risk tier**:
   ```console
   custos tier --base BASE
   ```
   Use `R2` for new public APIs and CLI subcommands, `R3` for persistence/concurrency contracts, and `R4` for verification harness contracts.
2. **Author contract artifacts first**:
   - Document requirements and negative/adversarial scenarios in OpenSpec `specs/` and `design.md`.
   - Select the matching acceptance profile (`pure`, `io`, `storage`, `optimizer`, `cli`).
3. **Freeze expectations before coding**:
   - Write independent contract tests covering happy paths, boundary inputs, and invalid arguments.
   - Commit the tests at `PLAN` and freeze them:
     ```console
     custos plan <change> --base BASE --profile <profile>
     ```

## Exit criteria

- Public signatures, error codes, and JSON payload shapes are documented in `design.md`.
- Every public parameter and dataclass attribute has a clear type and NumPy docstring contract.
- Independent contract tests are frozen before implementation begins.
