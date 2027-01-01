---
name: architecture-audit
description: Audit module boundaries, dependency direction, and risk-floor alignment across a codebase.
---

# Architecture Audit

Perform a focused structural audit of module boundaries, coupling, and risk-tier coverage before large refactors or `R3+` changes.

## When to use

- Before introducing a new subsystem, storage layer, or cross-cutting abstraction.
- When preparing an `R3` or `R4` change that touches core infrastructure, gates, or build configuration.
- When dependency cycles or leaky abstractions slow down testing.

## Inputs

- Repository `pyproject.toml` (`[tool.custos.risk_floor]` and `[tool.custos.hygiene]`).
- Active OpenSpec `proposal.md` and `design.md` (if auditing a proposed change).
- Target revision range (`BASE..HEAD`).

## Procedure

1. **Verify workspace health**:
   ```console
   custos doctor
   custos tier --base BASE
   ```
   Confirm the effective risk tier matches the architectural blast radius. Escalate if the change introduces cross-module coupling or modifies verification gates (`R4`).
2. **Map dependency direction**:
   - Inspect top-level imports across core packages.
   - Verify core runtime modules stay free of optional or dev-only imports (`pytest`, `tach`, `openspec`, heavy third-party libraries).
   - If `tach` is configured, run:
     ```console
     custos hygiene --imports
     ```
3. **Check risk-floor coverage**:
   - Confirm high-blast-radius paths (storage, locking, auth, CI, verification harness) are mapped to `R3` or `R4` in `[tool.custos.risk_floor]`.
   - Flag any sensitive path silently falling back to a lower `default_tier`.
4. **Verify packaging isolation**:
   ```console
   custos hygiene --wheel
   ```
   Ensure the built wheel imports cleanly without optional dependencies.

## Output format

Report findings in a compact table grouped by severity:
- **Blocking**: circular imports, undeclared runtime dependencies, missing `R3`/`R4` floor rules, or broken isolation.
- **Advisory**: high fan-in modules, duplicated helpers, or oversized files that should be split in a follow-up change.

## Exit criteria

- Every blocking boundary violation has a concrete file path and minimal remediation step.
- Risk-floor rules in `pyproject.toml` accurately reflect the audited module graph.
