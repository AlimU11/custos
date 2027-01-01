---
name: api-audit
description: Audit public Python APIs, CLI flags, exit codes, and NumPy docstrings for consistency and breaking changes.
---

# API Audit

Review public Python surfaces and CLI contracts against documented specifications to catch breaking changes, undocumented symbols, and inconsistent error handling.

## When to use

- Before merging `R2+` changes that add or alter public functions, classes, config options, or CLI flags.
- Prior to cutting a release or stabilizing an experimental interface.

## Procedure

1. **Run automated hygiene checks**:
   ```console
   custos hygiene --docs --examples --wheel
   ```
   Verify every public module, class, dataclass attribute, and function has complete English NumPy docstrings (`Parameters`/`Attributes`), documentation examples execute cleanly, and the wheel imports cleanly in isolation.
2. **Inspect public diff (`BASE..HEAD`)**:
   - Check every added, renamed, or removed public symbol in `src/`.
   - Confirm no internal helper leaked into `__all__` or public module namespaces.
   - Verify deprecated or changed parameters have explicit migration notes in OpenSpec specs.
3. **Audit CLI determinism and exit codes**:
   - Confirm every subcommand outputs compact deterministic JSON by default and supports `--format text`.
   - Confirm invalid arguments, dirty checkouts, and invalid configs return exit code `2` with stable machine-readable error codes.
   - Confirm policy and verification failures return exit code `1`.
4. **Verify test evidence**:
   ```console
   custos evidence --base BASE
   ```
   Ensure API contract tests were not weakened or suppressed during implementation.

## Output format

Summarize findings under three headings:
- **Breaking changes**: removed or incompatible public signatures, config keys, or JSON fields.
- **Documentation gaps**: missing NumPy sections, stale CLI examples, or undocumented error codes.
- **Contract inconsistencies**: exit-code mismatches or non-deterministic output formatting.

## Exit criteria

- `custos hygiene --docs --examples --wheel` exits `0`.
- Zero unintended breaking changes remain on the public API surface.
