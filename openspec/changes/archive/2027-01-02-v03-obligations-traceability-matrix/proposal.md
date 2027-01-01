# Change: Unified Obligations, Traceability, Parameterized Instance Freeze, and Strict Receipt Binding

## Why

After `v0.2.2` qualification and Wave 1 (`v03-gate-decomposition-and-dual-run`), three verification completeness gaps remain before `custos` can serve as a strict acceptance engine for multi-backend and specification-heavy projects:

1. **Parameterized test deselection bypasses frozen-test checks**: JUnit matching currently strips `[param]` suffixes, so deselecting one variant (e.g. `pytest -k "not test_adapter[ch]"`) still passes as long as another variant ran. Dynamic parameterization (`pytest_generate_tests` / fixtures) also cannot be frozen via AST alone.
2. **No machine-checked traceability or applicability matrix**: `acceptance.yaml` `schema_version: 1` freezes test functions but cannot answer which OpenSpec `Requirement` and `Scenario` each test guarantees, whether every delta scenario is mapped, which matrix coordinates are explicitly `UNSUPPORTED` vs silently `SKIPPED`/`NOT_COLLECTED`, or which guarantees are affected when a test changes.
3. **Incomplete `BASE..HEAD` receipt binding**: `custos accept` currently permits `base_sha: null` on all receipts, and `custos mutate` cannot record `base_sha`, leaving a gap against the `BASE..HEAD` receipt contract.

## What Changes

- Add `src/custos/_contracts/` (`obligations.py`, `traceability.py`, `applicability.py`) implementing the unified `Requirement -> Scenario -> Applicability -> Obligation -> Executable check -> Evidence` model with explicit 7-state classification (`PASSED`, `FAILED`, `SKIPPED`, `NOT_COLLECTED`, `ENV_ERROR`, `UNSUPPORTED`, `NOT_APPLICABLE`).
- Introduce opt-in `acceptance.yaml` `schema_version: 2` (preserving 100% backward compatibility with `schema_version: 1`) supporting `dimensions`, `requirements`, and append-only `frozen_instances`.
- Extend `src/custos/_adapters/pytest.py` with `collect_pytest_nodeids` (`pytest --collect-only -q --rootdir=<repo>`), full `[param]`-preserving JUnit parsing, and `check_frozen_instances_executed` (`tests.frozen_instance_not_executed`).
- Extend `src/custos/_adapters/openspec.py` with requirement/scenario extraction for traceability validation in `plan`, `verify`, `evidence`, and `archive-check`.
- Add `--freeze-instances` to `custos plan` (and `[tool.custos].freeze_instances`), `--plan` to `custos evidence` (reporting `affected_guarantees`), and `--base` to `custos mutate` while enforcing strict `base_sha` matching on `verify` and `dual_run` receipts in `custos accept`.
- Register `"src/custos/_contracts/**" = "R3"` in `[tool.custos.risk_floor]`.

## Impact

- **Affected specs**: `risk-gated-verification`, `evidence-and-mutations`
- **Risk tier**: `R3` (touches `_verification/`, `_adapters/`, `mutations.py`, and introduces `_contracts/`)
- **Backward compatibility**: 100% preserved for `acceptance.yaml` `schema_version: 1` and existing CLI invocations.
