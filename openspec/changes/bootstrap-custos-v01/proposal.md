# Proposal: Bootstrap custos v0.1

## Why

AI coding agents accelerate implementation faster than human review can catch subtle contract drift, weakened tests, or bypassed invariants. Existing ad-hoc verification scripts copied into individual repositories create maintenance overhead, cannot serve as a trusted external validator in CI, and impose the same heavy ceremony on trivial documentation edits as on storage or concurrency changes.

`custos` extracts a clean, reusable, Apache-2.0 verification harness and portable role skill pack into a standalone Python package with minimal dependencies (`pyyaml` and Python 3.12+ standard library).

## What Changes

- **Risk-tiered verification gate (`gate`)**:
  - Compute minimum risk tier (`R0`–`R4`) from `[tool.custos.risk_floor]` glob rules in `pyproject.toml`. Allow escalation; reject downgrade below the path floor.
  - Support OpenSpec `BASE -> PLAN -> HEAD` acceptance with profiled `acceptance.yaml` templates and append-only frozen tests for `R2+`.
  - Support both `pytest` and `unittest` runners via opt-in subprocess adapters.
  - Require a SHA-bound independent review verdict (`review.json`) for `R3+`, and dual-version self-test verification for `R4`.
- **Non-importing AST evidence review (`evidence`)**:
  - Compare `BASE..HEAD` test, fixture, and gate files directly from Git objects via `ast.parse` without importing candidate code.
  - Detect removed tests, removed or modified assertion bodies, added suppressions (`skip`/`xfail`), and added test doubles.
- **4-state semantic mutation oracle (`mutations`)**:
  - Classify targeted invariant counterexamples strictly as `KILLED`, `SURVIVED`, `INVALID`, or `INCONCLUSIVE`.
- **Package and documentation hygiene (`hygiene`)**:
  - Enforce English NumPy docstrings (`Parameters`/`Attributes`) on public Python symbols via AST.
  - Scan tracked files against configured forbidden regexes (leaks, disallowed patterns).
  - Verify isolated wheel import without optional dependencies and execute configured documentation code examples.
  - Provide an optional subprocess adapter for module-boundary checking (`tach`).
- **Bundled portable skill pack (`skills`)**:
  - Ship 8 concise, tool-agnostic role skills (`architecture-audit`, `api-design`, `api-audit`, `change-workflow`, `systematic-debugging`, `spec-compliance`, `code-review`, `release-audit`) inside the repository and wheel.
  - Provide `custos skills sync` and drift detection in `custos doctor`.

## Non-Goals (v0.1)

- No heavy external state database (no Dolt, SQLite ledger, or background daemon).
- No project-specific roadmap DAG validator or phase time-tracking clock in the core package.
- No bundled linters or typecheckers (`ruff`, `ty`, `pytest`, `tach` remain consumer-managed dev dependencies).

## Capabilities

### New Capabilities

- `risk-gated-verification`: Path-floor risk tiers (`R0`–`R4`), profiled acceptance plans, append-only test freeze, SHA-bound review verdicts, and OpenSpec `plan`/`verify`/`archive-check`.
- `evidence-and-mutations`: Non-importing AST anti-tamper evidence diff with assertion-body tracking and 4-state semantic mutation oracle.
- `hygiene-and-skills`: Public NumPy docstring enforcement, forbidden-pattern scanning, isolated wheel and documentation example execution, optional import-boundary adapter, and versioned skill-pack synchronization.
