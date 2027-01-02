# Design: v0.3.2 — Frozen Risk Tier Floor & Direct Git Object Reading

## Q08: Resolve Trusted `PLAN` Before Computing `effective_tier`

In `execution.py` (`run_verify`) and `acceptance.py` (`run_accept`):
1. Read working-tree `acceptance_doc` (if `change` is provided).
2. Determine candidate `plan_ref = frozen or (acceptance_doc.get("plan_sha") if acceptance_doc else None)`.
3. If `plan_ref` is available, resolve `pre_plan_sha = resolve_rev(repo_root, plan_ref)` and read `pre_trusted_doc, pre_tamper_errors = resolve_trusted_acceptance_doc(repo_root, plan_sha=pre_plan_sha, acceptance_doc=acceptance_doc, change=change)`.
4. Extract `frozen_tier = pre_trusted_doc.get("risk_tier")` (when `pre_trusted_doc` is a dict and `risk_tier` is a valid tier string).
5. Check for frozen tier downgrade:
   - If `declared_tier is not None` and `frozen_tier is not None` and `tier_rank(declared_tier) < tier_rank(frozen_tier)` → fail with `EXIT_FAIL`, `risk.frozen_tier_downgrade`.
   - If `acceptance_doc is not None` and `isinstance(acceptance_doc.get("risk_tier"), str)` and `frozen_tier is not None` and `tier_rank(acceptance_doc["risk_tier"]) < tier_rank(frozen_tier)` → fail with `EXIT_FAIL`, `risk.frozen_tier_downgrade`.
6. Compute `path_floor` via `resolve_path_floor(changed, config)` and `effective_declared = declared_tier or frozen_tier or (acceptance_doc.get("risk_tier") if acceptance_doc else None)`.
   - When `effective_declared` is set, ensure `effective_tier = max_tier(path_floor, frozen_tier, effective_declared)` if escalation applies, rejecting `declared_tier < path_floor` with `risk.downgrade_forbidden`.
7. In `custos accept`, when validating a `kind == "verify"` receipt:
   - If `isinstance(doc.get("effective_tier"), str)` and `tier_rank(doc["effective_tier"]) < rank`, append `accept.receipt_tier_insufficient` and do not mark the stage as satisfied.

## Q09: Direct Git Object Reading via `git cat-file -p`
- In `src/custos/_git.py`, change `show_file_at_rev` to run `run_git(repo_root, "cat-file", "-p", f"{rev}:{posix_path}")`, bypassing worktree `stat()` checks that trigger Windows `Filename too long` errors.
