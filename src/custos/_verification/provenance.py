"""Runtime provenance, repository doctor diagnostics, and risk-tier resolution."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from custos import __version__
from custos._adapters.openspec import find_nearest_openspec_dir
from custos._git import (
    GitError,
    list_changed_files,
    repo_toplevel,
    require_clean_checkout,
    resolve_rev,
    run_git,
)
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos.config import CustosConfig, RiskDowngradeError, resolve_effective_tier
from custos.skills import inspect_skills_status


def inspect_custos_runtime() -> dict[str, Any]:
    """Return runtime provenance for the running ``custos`` installation without absolute paths.

    Returns
    -------
    dict[str, Any]
        Provenance mapping with ``version``, ``editable``, ``git_sha``, and ``dirty``.
    """
    pkg_src = Path(__file__).resolve()
    repo_candidate = pkg_src.parents[3] if len(pkg_src.parents) >= 4 else None  # noqa: PLR2004
    if repo_candidate is not None and (repo_candidate / ".git").exists():
        short_sha: str | None = None
        try:
            short_sha = run_git(repo_candidate, "rev-parse", "--short=12", "HEAD").strip() or None
        except GitError:
            short_sha = None
        dirty: bool | None = None
        try:
            dirty = bool(run_git(repo_candidate, "status", "--porcelain").strip())
        except GitError:
            dirty = None
        return {
            "version": __version__,
            "editable": True,
            "git_sha": short_sha,
            "dirty": dirty,
        }
    return {
        "version": __version__,
        "editable": False,
        "git_sha": None,
        "dirty": None,
    }


def _is_within(child: Path, parent: Path) -> bool:
    """Return True if ``child`` is equal to or nested inside ``parent``."""
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    else:
        return True


def run_doctor(
    repo_root: Path,
    config: CustosConfig,
    *,
    skills_target: str | None = None,
) -> CommandResult:
    """Diagnose Git checkout, OpenSpec root isolation, and synced skill pack drift.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    skills_target : str or None, default=None
        Optional override for the synced skills directory.

    Returns
    -------
    CommandResult
        Health report with exit code ``0`` (healthy), ``1`` (policy/isolation
        or skill drift issue), or ``2`` (not a Git repository).
    """
    try:
        git_root = repo_toplevel(repo_root)
    except GitError as exc:
        return CommandResult(
            command="doctor",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    errors: list[dict[str, Any]] = []
    openspec_info: dict[str, Any] = {"enabled": config.openspec, "root": None}

    if config.openspec:
        nearest = find_nearest_openspec_dir(repo_root)
        if nearest is None:
            errors.append(
                {
                    "code": "openspec.missing",
                    "message": (
                        f"OpenSpec is enabled but no openspec/ directory exists in {git_root}."
                    ),
                }
            )
        elif not _is_within(nearest, git_root):
            openspec_info["root"] = str(nearest)
            errors.append(
                {
                    "code": "openspec.parent_root_rejected",
                    "message": (
                        f"Resolved OpenSpec root {nearest} lies outside active "
                        f"Git checkout {git_root}."
                    ),
                }
            )
        else:
            openspec_info["root"] = str(nearest)
            if not (nearest / "config.yaml").is_file() and not (nearest / "config.yml").is_file():
                errors.append(
                    {
                        "code": "openspec.config_missing",
                        "message": f"OpenSpec root {nearest} is missing config.yaml.",
                    }
                )

    target = skills_target or config.skills_target
    skills_info = inspect_skills_status(git_root, target=target)
    if skills_info.get("drift"):
        errors.append(
            {
                "code": "skills.drift_detected",
                "message": (
                    f"Synced skills in {target} are missing or out of date "
                    f"({skills_info.get('status')})."
                ),
            }
        )

    data: dict[str, Any] = {
        "custos": inspect_custos_runtime(),
        "git_root": str(git_root),
        "runner": config.runner,
        "openspec": openspec_info,
        "skills": skills_info,
    }
    if errors:
        return CommandResult(
            command="doctor",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    return CommandResult(command="doctor", status="pass", exit_code=EXIT_OK, data=data)


def run_tier(
    repo_root: Path,
    config: CustosConfig,
    *,
    base: str,
    head: str = "HEAD",
    declared: str | None = None,
) -> CommandResult:
    """Compute the path-floor and effective risk tier for ``base..head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    declared : str or None, default=None
        Optional explicitly declared risk tier.

    Returns
    -------
    CommandResult
        Structured tier report with exit code ``0`` (accepted), ``1``
        (downgrade rejected), or ``2`` (dirty checkout / invalid revision).
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changed = list_changed_files(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="tier",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    try:
        effective, floor, per_file = resolve_effective_tier(changed, config, declared=declared)
    except RiskDowngradeError as exc:
        return CommandResult(
            command="tier",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "floor_tier": exc.floor,
                "declared_tier": exc.declared,
            },
            errors=({"code": exc.code, "message": str(exc)},),
        )

    return CommandResult(
        command="tier",
        status="pass",
        exit_code=EXIT_OK,
        data={
            "base_sha": base_sha,
            "head_sha": head_sha,
            "floor_tier": floor,
            "effective_tier": effective,
            "declared_tier": declared,
            "changed_files": per_file,
        },
    )
