## 1. Freeze Independent Tests (PLAN Commit)
- [x] 1.1 Write independent positive and adversarial tests in `tests/test_profiles_and_examples.py` covering:
  - Custom profile `.custos/profiles/metric.yaml` extending built-in `pure` monotonically (inherits checks, adds obligations, raises `default_tier`)
  - Profile inheritance cycle (`a -> b -> a`) fails with `profile.cycle_detected`
  - Profile downgrading parent `default_tier` or dropping parent obligations fails with `profile.downgrade_forbidden`
  - Custom `[[tool.custos.hygiene.example_handlers]]` for `yaml` supporting `validate`, `compile`, `execute`, `expect_error`, and skipping `fragment`
  - Failing custom example block reports `hygiene.docs_example_failed` with `path`, `language`, `mode`, `block_index`
  - Built-in `python` documentation examples continue to work unchanged
- [x] 1.2 Verify new tests fail against `master` and commit OpenSpec + frozen tests as the `PLAN` commit

## 2. Implementation
- [x] 2.1 Add `ExampleHandlerConfig`, `HygieneConfig.example_handlers`, and `CustosConfig.profiles_dir` to `src/custos/config.py`
- [x] 2.2 Create `src/custos/_contracts/profiles.py` with monotonic profile loading and inheritance validation
- [x] 2.3 Integrate custom profile loading into `src/custos/_verification/planning.py` and `src/custos/cli.py`
- [x] 2.4 Extend `check_docs_examples` and `run_hygiene` in `src/custos/hygiene.py` for pluggable example handlers and `custos:mode=...`
- [x] 2.5 Update `README.md` with custom profiles and pluggable example handlers documentation

## 3. Verification & Dogfooding
- [x] 3.1 Run `ruff check .`, `ty check --error-on-warning`, `pytest`, `openspec validate --strict`, and full `custos` dogfooding (`doctor`, `hygiene`, `tier`, `evidence`, `archive-check`)
