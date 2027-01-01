# Change: Extensible Acceptance Profiles and Pluggable Documentation Example Handlers

## Why

Consumers with domain-specific verification needs (such as metric libraries, SQL adapters, or YAML-first configuration engines) need two extensibility points without modifying `custos` internals:

1. **Consumer-defined acceptance profiles**: Built-in profiles (`pure`, `io`, `storage`, `optimizer`, `cli`) cannot capture project-specific obligation sets (e.g. `metric` extending `pure` with `independent_reference`, `null_semantics`, `backend_equivalence`). Custom profiles must inherit monotonically so child profiles can only add obligations or raise `default_tier`, never weaken parent guarantees.
2. **Pluggable documentation example handlers**: `custos hygiene --examples` currently executes only `python` fenced blocks. YAML-first or DSL-driven projects need configurable handlers for other fence languages supporting explicit modes (`validate`, `compile`, `execute`, `expect_error`, `fragment`).

## What Changes

- Add `src/custos/_contracts/profiles.py` loading built-in and project-local profiles from `[tool.custos].profiles_dir` (default `.custos/profiles/`) with monotonic `extends` resolution, cycle detection (`profile.cycle_detected`), and downgrade rejection (`profile.downgrade_forbidden`).
- Update `custos plan --profile` to accept any built-in or project-local profile name (removing the hardcoded 5-profile CLI `choices` restriction) and record resolved checks/obligations in `acceptance.yaml`.
- Extend `[tool.custos.hygiene]` with `[[tool.custos.hygiene.example_handlers]]` (`language`, `command`, `modes`, `default_mode`) and update `check_docs_examples` to parse Markdown fence info strings (` ```yaml custos:mode=execute `), skip `fragment` unless opted in, substitute `{python}`, `{mode}`, `{example}`, `{source_file}`, `{block_index}`, and verify exit code `0`.

## Impact

- **Affected specs**: `risk-gated-verification`, `hygiene-and-skills`
- **Risk tier**: `R2` (touches `config.py`, `hygiene.py`, `cli.py`, `_contracts/profiles.py`, `_verification/planning.py`)
- **Backward compatibility**: 100% preserved for built-in profiles and default `python` Markdown example execution.
