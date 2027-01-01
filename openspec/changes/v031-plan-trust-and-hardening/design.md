# Design: v0.3.1 — PLAN Trust Boundary Hardening and Qualification Fixes

## Q01 & Q02: Git-Trusted `PLAN` Commit Containing `acceptance.yaml`

Workflow:
```text
BASE --o--> expectations_sha (tests) --o--> PLAN (committed acceptance.yaml) --o--> HEAD (implementation)
```

- `custos plan` writes `expectations_sha: <head_sha>` (and keeps `plan_sha: <head_sha>` for backward compatibility with `v0.2`/`v0.3.0`).
- In `resolve_trusted_frozen_inventory`:
  - When `--frozen PLAN` is passed and `openspec/changes/<change>/acceptance.yaml` exists at `PLAN` in Git:
    - Load `git_acc = yaml.safe_load(show_file_at_rev(repo_root, plan_sha, rel_acc))`.
    - Accept `doc_exp_sha` (`expectations_sha` or `plan_sha`) if `doc_exp_sha == plan_sha` OR (`is_ancestor(base_sha, doc_exp_sha)` and `is_ancestor(doc_exp_sha, plan_sha)` and `collect_frozen_inventory(base_sha, doc_exp_sha) == collect_frozen_inventory(base_sha, plan_sha)`).
    - Compare all protected keys of working-tree `acceptance_doc` against `git_acc`:
      `("schema_version", "profile", "risk_tier", "dimensions", "requirements", "obligations", "frozen_instances", "allow_empty_reason")`.
      Any mismatch emits `plan.acceptance_tampered`, and `verify`/`accept` evaluate using the Git-trusted `git_acc` (never the tampered working tree!).
  - When `frozen_instances` is expected at `PLAN` (e.g. `schema_version == 2` with `frozen_instances` or `config.freeze_instances`) and `PLAN` commit has `acceptance.yaml`, `git_acc["frozen_instances"]` is always authoritative.

## Q03: Reject Empty `applies_to` Lists
- In `_expand_applies_to` (`src/custos/_contracts/applicability.py`): if `isinstance(spec, list) and len(spec) == 0`, append error `matrix.empty_applies_to`.

## Q04: Static Append-Only `@pytest.mark.parametrize` Extension
- In `src/custos/_verification/planning.py`: add `_is_append_only_parametrize_extension(plan_source, head_source, test_name) -> bool`.
- When `current.body_hash != expected["body_hash"]`, compare the AST of the frozen function at `PLAN` and `HEAD`:
  - Function name, args, returns, body statements, and all non-`parametrize` decorators must be AST-identical.
  - Every `@pytest.mark.parametrize(argnames, argvalues, ...)` decorator must have identical `argnames` and keyword arguments (`ids` if present must also be append-only literal list), `argvalues` must be `ast.List` or `ast.Tuple` of literal/constant AST nodes, and the `PLAN` elements must be an exact AST prefix of the `HEAD` elements (`len(head_elts) >= len(plan_elts)` and `ast.dump(plan_elts[i]) == ast.dump(head_elts[i])` for all `i < len(plan_elts)`).
  - If true, permit without `plan.frozen_test_modified`; otherwise reject as before.

## Q05: `ENV_ERROR` vs `NOT_COLLECTED` on Pytest Invocation Failure
- In `run_pytest_detailed` (`src/custos/_adapters/pytest.py`): if `not junit_path.is_file()` or `proc.returncode in (2, 3, 4)`, return `detailed_outcomes = None` (type `list[...] | None`).
- `execution.py` passes `detailed_outcomes` to `evaluate_obligation_evidence`, which already classifies `detailed_outcomes is None` as `ObligationState.ENV_ERROR`.

## Q06: `dual-run` Scenario ID Format
- Change `f"scenario:{idx}"` to `f"scenario-{idx}"` in `src/custos/_verification/dual_run.py`.

## Q07: Profile Obligation Validation & `minimum_tier`
- In `src/custos/_contracts/profiles.py`:
  - Validate every entry in `obligations` is a `dict` with non-empty string `id`; otherwise raise `ProfileError(..., code="profile.invalid_obligation", is_policy_failure=False)`.
  - Propagate `minimum_tier` monotonically across `extends` (`max_tier(parent.minimum_tier, child.minimum_tier)`, rejecting downgrade below parent `minimum_tier`).
  - In `run_plan`, if `declared_tier` is explicitly provided and `tier_rank(declared_tier) < tier_rank(template["minimum_tier"])`, fail with `EXIT_FAIL` and `profile.downgrade_forbidden`.
