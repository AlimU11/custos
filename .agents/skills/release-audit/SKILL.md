---
name: release-audit
description: Verify packaging, wheel isolation, hygiene, leak scans, and self-tests before tagging a release.
---

# Release Audit

Run a complete pre-release verification pass to confirm the repository is clean, self-contained, properly packaged, and free of leaks or skill drift.

## When to use

- Before tagging a version, publishing a wheel, or archiving a milestone OpenSpec change.
- After any `R4` change affecting `pyproject.toml`, CI workflows, or verification gates.

## Procedure

1. **Check repository and OpenSpec health**:
   ```console
   custos doctor
   custos skills status
   ```
   Confirm zero skill drift and clean OpenSpec root isolation.
2. **Run full hygiene suite**:
   ```console
   custos hygiene --docs --leaks --wheel --examples
   ```
   Verify:
   - All public Python modules, classes, dataclass fields, and functions have valid English NumPy docstrings.
   - Zero forbidden patterns or private/corporate references exist in tracked files.
   - The built wheel installs and imports cleanly in an isolated environment without dev dependencies.
   - Configured documentation code examples execute cleanly.
3. **Run static checks and full test suite**:
   - Run linter (`ruff check .`), type checker (`ty check --error-on-warning`), and test runner (`pytest` or `unittest`), including Stage-0 temporary Git repository self-tests.
4. **Verify release range evidence**:
   ```console
   custos evidence --base BASE
   custos tier --base BASE
   ```
   Confirm no test weakening or unreviewed `R3`/`R4` changes remain.
5. **Confirm archive readiness (if applicable)**:
   ```console
   custos archive-check <archived> --base BASE [--frozen PLAN]
   ```

## Exit criteria

- `custos doctor`, `custos hygiene`, `custos evidence`, linter, type checker, and all tests exit `0`.
- Clean wheel builds and imports without optional dependencies.
- Working tree is clean and ready for human-approved tagging or publishing.
