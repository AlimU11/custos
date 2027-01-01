"""Plan freezing, AST inventory reconstruction from Git, and frozen-test verification."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import yaml

from custos._git import (
    GitError,
    is_ancestor,
    list_changed_files,
    list_changed_status,
    require_clean_checkout,
    resolve_rev,
    show_file_at_rev,
)
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos.config import (
    CustosConfig,
    RiskDowngradeError,
    glob_match,
    resolve_effective_tier,
    tier_rank,
)
from custos.evidence import analyze_python_source
from custos.schemas import load_acceptance_template

if TYPE_CHECKING:
    from pathlib import Path

_TIER_R2_RANK = 2


def collect_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    base_sha: str,
    plan_sha: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Build an AST inventory of ``test_*`` functions changed in ``base_sha..plan_sha``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base_sha : str
        Base commit SHA.
    plan_sha : str
        Plan commit SHA.

    Returns
    -------
    dict[str, dict[str, dict[str, Any]]]
        Mapping of relative test file paths to frozen ``test_*`` AST metrics.
    """
    inventory: dict[str, dict[str, dict[str, Any]]] = {}
    for status, path, _old in list_changed_status(repo_root, base_sha, plan_sha):
        if status == "D" or not path.endswith(".py"):
            continue
        if not any(glob_match(path, pattern) for pattern in config.evidence_paths):
            continue
        summary = analyze_python_source(show_file_at_rev(repo_root, plan_sha, path))
        if not summary.tests:
            continue
        inventory[path] = {
            name: {
                "body_hash": metrics.body_hash,
                "assertions": metrics.assertions,
                "assertion_hashes": list(metrics.assertion_hashes),
                "suppressions": list(metrics.suppressions),
            }
            for name, metrics in sorted(summary.tests.items())
        }
    return inventory


def check_frozen_tests(
    repo_root: Path,
    head_sha: str,
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Verify every frozen ``test_*`` remains present and unmodified at ``head_sha``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    head_sha : str
        Target commit SHA.
    frozen_inventory : dict[str, dict[str, dict[str, Any]]]
        Trusted frozen test inventory reconstructed from ``PLAN``.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error code ``plan.frozen_test_modified``.
    """
    violations: list[dict[str, Any]] = []
    for rel_path, frozen_tests in sorted(frozen_inventory.items()):
        try:
            source = show_file_at_rev(repo_root, head_sha, rel_path)
            summary = analyze_python_source(source)
        except (GitError, SyntaxError) as exc:
            violations.append(
                {
                    "code": "plan.frozen_test_modified",
                    "message": (
                        f"Frozen test file missing or unreadable at {head_sha[:8]}: "
                        f"{rel_path} ({exc})"
                    ),
                    "path": rel_path,
                }
            )
            continue

        for test_name, expected in sorted(frozen_tests.items()):
            current = summary.tests.get(test_name)
            if current is None:
                violations.append(
                    {
                        "code": "plan.frozen_test_modified",
                        "message": f"Frozen test '{test_name}' was deleted from {rel_path}.",
                        "path": rel_path,
                        "test": test_name,
                    }
                )
                continue
            if current.body_hash != expected.get("body_hash"):
                violations.append(
                    {
                        "code": "plan.frozen_test_modified",
                        "message": (
                            f"Frozen test '{test_name}' in {rel_path} was modified after PLAN."
                        ),
                        "path": rel_path,
                        "test": test_name,
                    }
                )
                continue
            expected_supp = set(expected.get("suppressions", []))
            added_supp = sorted(set(current.suppressions) - expected_supp)
            if added_supp:
                violations.append(
                    {
                        "code": "plan.frozen_test_modified",
                        "message": (
                            f"Frozen test '{test_name}' in {rel_path} added "
                            f"suppressions: {added_supp}"
                        ),
                        "path": rel_path,
                        "test": test_name,
                    }
                )
    return violations


def resolve_trusted_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    *,
    base_sha: str,
    head_sha: str,
    acceptance_doc: dict[str, Any] | None,
    frozen_arg: str | None,
) -> tuple[dict[str, dict[str, dict[str, Any]]] | None, str | None, list[dict[str, Any]], bool]:
    """Reconstruct frozen test inventory from Git objects at PLAN and check ancestry/tampering.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base_sha : str
        Resolved ``BASE`` commit SHA.
    head_sha : str
        Resolved ``HEAD`` commit SHA.
    acceptance_doc : dict[str, Any] or None
        Parsed ``acceptance.yaml`` mapping, if present.
    frozen_arg : str or None
        Optional explicit ``--frozen`` revision argument.

    Returns
    -------
    tuple[dict[str, dict[str, dict[str, Any]]] | None, str | None, list[dict[str, Any]], bool]
        ``(trusted_inventory, plan_sha, errors, is_tool_error)``.
    """
    errors: list[dict[str, Any]] = []
    try:
        if not is_ancestor(repo_root, base_sha, head_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"BASE ({base_sha[:8]}) is not an ancestor of HEAD ({head_sha[:8]})."
                    ),
                }
            )
    except GitError as exc:
        return None, None, [{"code": exc.code, "message": str(exc)}], True

    raw_doc_plan = acceptance_doc.get("plan_sha") if acceptance_doc is not None else None
    doc_plan_sha: str | None = None
    if isinstance(raw_doc_plan, str) and raw_doc_plan.strip():
        try:
            doc_plan_sha = resolve_rev(repo_root, raw_doc_plan.strip())
        except GitError as exc:
            return None, None, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    explicit_plan_sha: str | None = None
    if frozen_arg is not None:
        try:
            explicit_plan_sha = resolve_rev(repo_root, frozen_arg)
        except GitError as exc:
            return None, None, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    plan_sha = explicit_plan_sha or doc_plan_sha
    if plan_sha is None:
        return None, None, errors, False

    if (
        explicit_plan_sha is not None
        and doc_plan_sha is not None
        and explicit_plan_sha != doc_plan_sha
    ):
        errors.append(
            {
                "code": "plan.acceptance_tampered",
                "message": (
                    f"acceptance.yaml plan_sha ({doc_plan_sha[:8]}) does not match "
                    f"--frozen PLAN ({explicit_plan_sha[:8]})."
                ),
            }
        )

    if acceptance_doc is not None:
        raw_doc_base = acceptance_doc.get("base_sha")
        if isinstance(raw_doc_base, str) and raw_doc_base.strip():
            try:
                doc_base_sha = resolve_rev(repo_root, raw_doc_base.strip())
            except GitError:
                doc_base_sha = raw_doc_base.strip()
            if doc_base_sha != base_sha:
                errors.append(
                    {
                        "code": "plan.acceptance_tampered",
                        "message": (
                            f"acceptance.yaml base_sha ({doc_base_sha[:8]}) does not match "
                            f"BASE ({base_sha[:8]})."
                        ),
                    }
                )

    try:
        if not is_ancestor(repo_root, base_sha, plan_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"BASE ({base_sha[:8]}) is not an ancestor of PLAN ({plan_sha[:8]})."
                    ),
                }
            )
        if not is_ancestor(repo_root, plan_sha, head_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"PLAN ({plan_sha[:8]}) is not an ancestor of HEAD ({head_sha[:8]})."
                    ),
                }
            )
        trusted_inventory = collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
    except (GitError, SyntaxError) as exc:
        return None, plan_sha, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    if (
        acceptance_doc is not None
        and isinstance(acceptance_doc.get("frozen_tests"), dict)
        and acceptance_doc["frozen_tests"] != trusted_inventory
    ):
        errors.append(
            {
                "code": "plan.acceptance_tampered",
                "message": (
                    f"acceptance.yaml frozen_tests does not match Git objects at PLAN "
                    f"({plan_sha[:8]})."
                ),
            }
        )

    return trusted_inventory, plan_sha, errors, False


def run_plan(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str,
    base: str,
    head: str = "HEAD",
    profile: str = "pure",
    declared_tier: str | None = None,
    allow_empty_reason: str | None = None,
) -> CommandResult:
    """Freeze independent expectations and test AST inventory into ``acceptance.yaml``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    change : str
        Active OpenSpec change directory name under ``openspec/changes/``.
    base : str
        Base Git revision prior to the change.
    head : str, default="HEAD"
        ``PLAN`` commit revision containing frozen tests.
    profile : str, default="pure"
        Acceptance profile template (``pure``, ``io``, ``storage``, ``optimizer``, ``cli``).
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier (must be ``>= floor``).
    allow_empty_reason : str or None, default=None
        Optional explicit justification permitting an empty frozen test set at ``R2+``.

    Returns
    -------
    CommandResult
        Structured plan summary with exit code ``0``, ``1`` (downgrade or empty
        frozen tests), or ``2`` (dirty checkout / missing change).
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        plan_sha = resolve_rev(repo_root, head)
        if not is_ancestor(repo_root, base_sha, plan_sha):
            return CommandResult(
                command="plan",
                status="fail",
                exit_code=EXIT_FAIL,
                data={"base_sha": base_sha, "plan_sha": plan_sha},
                errors=(
                    {
                        "code": "plan.invalid_ancestry",
                        "message": (
                            f"BASE ({base_sha[:8]}) is not an ancestor of PLAN ({plan_sha[:8]})."
                        ),
                    },
                ),
            )
        changed = list_changed_files(repo_root, base_sha, plan_sha)
    except GitError as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    change_dir = repo_root / "openspec" / "changes" / change
    if not change_dir.is_dir():
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={"change": change},
            errors=(
                {
                    "code": "openspec.change_missing",
                    "message": f"OpenSpec change directory not found: {change_dir}",
                },
            ),
        )

    try:
        template = load_acceptance_template(profile)
    except ValueError as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={"profile": profile},
            errors=({"code": "plan.invalid_profile", "message": str(exc)},),
        )

    effective_declared = declared_tier or str(template.get("default_tier", "R2"))
    try:
        effective, floor, _per_file = resolve_effective_tier(
            changed, config, declared=effective_declared
        )
    except RiskDowngradeError as exc:
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={"floor_tier": exc.floor, "declared_tier": exc.declared},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    try:
        frozen_inventory = collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
    except (GitError, SyntaxError) as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "plan.freeze_failed", "message": str(exc)},),
        )

    frozen_count = sum(len(tests) for tests in frozen_inventory.values())
    trimmed_reason = allow_empty_reason.strip() if allow_empty_reason else ""
    if tier_rank(effective) >= _TIER_R2_RANK and frozen_count == 0 and not trimmed_reason:
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "change": change,
                "profile": profile,
                "base_sha": base_sha,
                "plan_sha": plan_sha,
                "floor_tier": floor,
                "effective_tier": effective,
                "frozen_test_count": 0,
            },
            errors=(
                {
                    "code": "plan.empty_frozen_tests",
                    "message": (
                        "R2+ plan requires at least one frozen test_* function between "
                        "BASE and PLAN (or an explicit --allow-empty-reason)."
                    ),
                },
            ),
        )

    acceptance_doc: dict[str, Any] = {
        "schema_version": template.get("schema_version", 1),
        "change": change,
        "profile": profile,
        "risk_tier": effective,
        "base_sha": base_sha,
        "plan_sha": plan_sha,
        "checks": template.get("checks", []),
        "frozen_tests": frozen_inventory,
    }
    if trimmed_reason:
        acceptance_doc["allow_empty_reason"] = trimmed_reason
    acceptance_path = change_dir / "acceptance.yaml"
    acceptance_path.write_text(
        yaml.safe_dump(acceptance_doc, sort_keys=False),
        encoding="utf-8",
    )

    return CommandResult(
        command="plan",
        status="pass",
        exit_code=EXIT_OK,
        data={
            "change": change,
            "profile": profile,
            "base_sha": base_sha,
            "plan_sha": plan_sha,
            "floor_tier": floor,
            "effective_tier": effective,
            "acceptance_path": str(acceptance_path),
            "frozen_test_count": frozen_count,
        },
    )
