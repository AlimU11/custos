"""Risk-gated OpenSpec verification engine (doctor, tier, plan, verify, archive-check)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from custos._git import (
    GitError,
    list_changed_files,
    list_changed_status,
    repo_toplevel,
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
from custos.evidence import analyze_python_source, run_evidence
from custos.schemas import load_acceptance_template
from custos.skills import inspect_skills_status

_UNCHECKED_TASK_RE = re.compile(r"^\s*[-*]\s+\[\s\]", re.MULTILINE)
_TIER_R2_RANK = 2
_TIER_R3_RANK = 3
_TIER_R4_RANK = 4


def _find_nearest_openspec_dir(start: Path) -> Path | None:
    """Walk upward from ``start`` looking for an ``openspec`` directory."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        probe = candidate / "openspec"
        if probe.is_dir():
            return probe.resolve()
    return None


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
        nearest = _find_nearest_openspec_dir(repo_root)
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


def _collect_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    base_sha: str,
    plan_sha: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Build an AST inventory of ``test_*`` functions changed in ``base_sha..plan_sha``."""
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


def run_plan(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str,
    base: str,
    head: str = "HEAD",
    profile: str = "pure",
    declared_tier: str | None = None,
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

    Returns
    -------
    CommandResult
        Structured plan summary with exit code ``0``, ``1`` (downgrade), or
        ``2`` (dirty checkout / missing change).
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        plan_sha = resolve_rev(repo_root, head)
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
        frozen_inventory = _collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
    except (GitError, SyntaxError) as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "plan.freeze_failed", "message": str(exc)},),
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
    acceptance_path = change_dir / "acceptance.yaml"
    acceptance_path.write_text(
        yaml.safe_dump(acceptance_doc, sort_keys=False),
        encoding="utf-8",
    )

    frozen_count = sum(len(tests) for tests in frozen_inventory.values())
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


def _check_frozen_tests(
    repo_root: Path,
    head_sha: str,
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Verify every frozen ``test_*`` remains present and unmodified at ``head_sha``."""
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


def _resolve_runner_python(
    repo_root: Path,
    config: CustosConfig,
    override: str | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve the Python interpreter used to run target repository tests."""
    explicit = override or config.runner_python
    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        resolved = candidate.resolve()
        if not resolved.is_file():
            return None, f"Configured runner_python not found: {resolved}"
        return resolved, None

    for rel in (Path(".venv/Scripts/python.exe"), Path(".venv/bin/python")):
        venv_py = repo_root / rel
        if venv_py.is_file():
            return venv_py.resolve(), None

    return Path(sys.executable).resolve(), None


def _run_test_runner(repo_root: Path, runner: str, python_exe: Path) -> tuple[bool, str]:
    """Execute the configured test runner subprocess (``pytest`` or ``unittest``)."""
    if runner == "pytest":
        cmd = [str(python_exe), "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    else:
        cmd = [str(python_exe), "-m", "unittest", "discover", "-s", "tests"]

    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        cmd,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, output


def _run_stand_commands(
    repo_root: Path,
    commands: tuple[tuple[str, ...], ...],
    python_exe: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute configured ``--stage stand`` commands with ``{python}`` substitution."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    py_str = str(python_exe)

    for raw_cmd in commands:
        cmd = [py_str if part == "{python}" else part for part in raw_cmd]
        try:
            proc = subprocess.run(
                cmd,
                cwd=repo_root,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as exc:
            results.append({"command": cmd, "passed": False, "exit_code": EXIT_ERROR})
            errors.append(
                {
                    "code": "stand.command_failed",
                    "command": cmd,
                    "message": f"Failed to execute stand command {cmd}: {exc}",
                }
            )
            continue

        passed = proc.returncode == 0
        results.append({"command": cmd, "passed": passed, "exit_code": proc.returncode})
        if not passed:
            output = (proc.stdout + "\n" + proc.stderr).strip()
            errors.append(
                {
                    "code": "stand.command_failed",
                    "command": cmd,
                    "exit_code": proc.returncode,
                    "message": f"Stand command exited with code {proc.returncode}: {' '.join(cmd)}",
                    "details": output[-1000:],
                }
            )
    return results, errors


def _verify_review_verdict(
    review_path: str | None,
    *,
    base_sha: str,
    head_sha: str,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool]:
    """Validate SHA-bound ``review.json`` for ``R3+`` verification.

    Returns ``(parsed_review, errors, is_tool_error)``.
    """
    if not review_path:
        return (
            None,
            [
                {
                    "code": "review.missing",
                    "message": (
                        "R3+ verification requires --review pointing to a SHA-bound review.json."
                    ),
                }
            ],
            False,
        )

    path = Path(review_path)
    if not path.is_file():
        return (
            None,
            [{"code": "review.invalid", "message": f"Review file not found: {path}"}],
            True,
        )

    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (
            None,
            [{"code": "review.invalid", "message": f"Failed to parse review file {path}: {exc}"}],
            True,
        )

    if not isinstance(doc, dict):
        return (
            None,
            [{"code": "review.invalid", "message": "Review JSON must be an object."}],
            True,
        )

    errors: list[dict[str, Any]] = []
    if doc.get("base_sha") != base_sha or doc.get("reviewed_sha") != head_sha:
        errors.append(
            {
                "code": "review.sha_mismatch",
                "message": (
                    f"review.json SHAs (base={doc.get('base_sha')}, "
                    f"reviewed={doc.get('reviewed_sha')}) "
                    f"do not match verified range ({base_sha}..{head_sha})."
                ),
            }
        )
    if doc.get("verdict") != "pass":
        errors.append(
            {
                "code": "review.not_passed",
                "message": f"review.json verdict must be 'pass', got {doc.get('verdict')!r}.",
            }
        )
    return doc, errors, False


def run_verify(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str | None = None,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
    stage: str = "local",
    review_path: str | None = None,
    declared_tier: str | None = None,
    runner_python: str | None = None,
) -> CommandResult:
    """Execute risk-tiered verification gates (``R0``-``R4``) across ``base..head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    change : str or None, default=None
        Optional OpenSpec change name containing ``acceptance.yaml``.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    frozen : str or None, default=None
        Optional ``PLAN`` commit SHA overriding or supplying the frozen test baseline.
    stage : str, default="local"
        Verification stage (``"local"`` or ``"stand"``).
    review_path : str or None, default=None
        Path to SHA-bound ``review.json`` required for ``R3+``.
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier.
    runner_python : str or None, default=None
        Optional Python interpreter path overriding ``[tool.custos].runner_python``.

    Returns
    -------
    CommandResult
        Structured verification report with exit code ``0``, ``1``, or ``2``.
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changed = list_changed_files(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="verify",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    acceptance_doc: dict[str, Any] | None = None
    if change is not None:
        acc_path = repo_root / "openspec" / "changes" / change / "acceptance.yaml"
        if acc_path.is_file():
            try:
                loaded = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    acceptance_doc = loaded
            except (OSError, yaml.YAMLError) as exc:
                return CommandResult(
                    command="verify",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={},
                    errors=({"code": "plan.acceptance_invalid", "message": str(exc)},),
                )

    effective_declared = declared_tier
    if effective_declared is None and acceptance_doc is not None:
        raw_tier = acceptance_doc.get("risk_tier")
        if isinstance(raw_tier, str):
            effective_declared = raw_tier

    try:
        effective_tier, floor_tier, _per_file = resolve_effective_tier(
            changed, config, declared=effective_declared
        )
    except RiskDowngradeError as exc:
        return CommandResult(
            command="verify",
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

    rank = tier_rank(effective_tier)
    errors: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}

    if rank >= 1:
        ev_res = run_evidence(repo_root, config, base=base_sha, head=head_sha)
        checks["evidence"] = ev_res.status
        if ev_res.exit_code != EXIT_OK:
            errors.extend(ev_res.errors)

        python_exe, py_err = _resolve_runner_python(repo_root, config, override=runner_python)
        if python_exe is None:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                },
                errors=({"code": "tests.runner_python_missing", "message": py_err or ""},),
            )

        tests_ok, test_output = _run_test_runner(repo_root, config.runner, python_exe)
        checks["tests"] = {
            "runner": config.runner,
            "python": str(python_exe),
            "passed": tests_ok,
        }
        if not tests_ok:
            errors.append(
                {
                    "code": "tests.failed",
                    "message": f"Test runner '{config.runner}' failed.",
                    "details": test_output[-1000:],
                }
            )

    if rank >= _TIER_R2_RANK:
        frozen_inventory: dict[str, dict[str, dict[str, Any]]] | None = None
        if acceptance_doc is not None and isinstance(acceptance_doc.get("frozen_tests"), dict):
            frozen_inventory = acceptance_doc["frozen_tests"]
        elif frozen is not None:
            try:
                frozen_sha = resolve_rev(repo_root, frozen)
                frozen_inventory = _collect_frozen_inventory(
                    repo_root, config, base_sha, frozen_sha
                )
            except (GitError, SyntaxError) as exc:
                return CommandResult(
                    command="verify",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={},
                    errors=({"code": "plan.frozen_invalid", "message": str(exc)},),
                )

        if frozen_inventory is None:
            errors.append(
                {
                    "code": "plan.acceptance_missing",
                    "message": (
                        "R2+ verification requires a frozen PLAN (acceptance.yaml or --frozen SHA)."
                    ),
                }
            )
        else:
            freeze_violations = _check_frozen_tests(repo_root, head_sha, frozen_inventory)
            checks["frozen_tests"] = "fail" if freeze_violations else "pass"
            errors.extend(freeze_violations)

    if rank >= _TIER_R3_RANK:
        review_doc, review_errors, is_tool_error = _verify_review_verdict(
            review_path, base_sha=base_sha, head_sha=head_sha
        )
        checks["review"] = "pass" if not review_errors else "fail"
        if is_tool_error:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                },
                errors=tuple(review_errors),
            )
        errors.extend(review_errors)
        if review_doc is not None:
            checks["review_verdict"] = review_doc.get("verdict")

    if stage == "stand":
        if not config.stand_commands:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "stage": stage,
                },
                errors=(
                    {
                        "code": "stand.commands_unconfigured",
                        "message": (
                            "verify --stage stand requires [tool.custos].stand_commands "
                            "in pyproject.toml."
                        ),
                    },
                ),
            )
        python_exe, py_err = _resolve_runner_python(repo_root, config, override=runner_python)
        if python_exe is None:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "stage": stage,
                },
                errors=({"code": "tests.runner_python_missing", "message": py_err or ""},),
            )
        stand_results, stand_errors = _run_stand_commands(
            repo_root, config.stand_commands, python_exe
        )
        checks["stand"] = stand_results
        errors.extend(stand_errors)

    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "stage": stage,
        "dual_run_required": rank >= _TIER_R4_RANK,
        "checks": checks,
    }

    if errors:
        return CommandResult(
            command="verify",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    return CommandResult(command="verify", status="pass", exit_code=EXIT_OK, data=data)


def run_archive_check(
    repo_root: Path,
    config: CustosConfig,
    *,
    archived: str,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
) -> CommandResult:
    """Verify an archived OpenSpec change has completed tasks and intact evidence.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    archived : str
        Archived directory name under ``openspec/changes/archive/`` or relative path.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    frozen : str or None, default=None
        Optional ``PLAN`` commit SHA for frozen-test verification.

    Returns
    -------
    CommandResult
        Structured archive verification result with exit code ``0``, ``1``, or ``2``.
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
    except GitError as exc:
        return CommandResult(
            command="archive-check",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    arch_path = Path(archived)
    if not arch_path.is_absolute():
        candidate = repo_root / "openspec" / "changes" / "archive" / archived
        arch_path = candidate if candidate.is_dir() else (repo_root / archived)

    if not arch_path.is_dir():
        return CommandResult(
            command="archive-check",
            status="error",
            exit_code=EXIT_ERROR,
            data={"archived": archived},
            errors=(
                {
                    "code": "archive.missing",
                    "message": f"Archived change directory not found: {arch_path}",
                },
            ),
        )

    errors: list[dict[str, Any]] = []
    tasks_file = arch_path / "tasks.md"
    if not tasks_file.is_file():
        errors.append(
            {
                "code": "archive.tasks_missing",
                "message": f"Archived change is missing tasks.md: {arch_path}",
            }
        )
    else:
        tasks_text = tasks_file.read_text(encoding="utf-8")
        if _UNCHECKED_TASK_RE.search(tasks_text):
            errors.append(
                {
                    "code": "archive.incomplete_tasks",
                    "message": f"Archived change still contains unchecked tasks in {tasks_file}.",
                }
            )

    ev_res = run_evidence(repo_root, config, base=base_sha, head=head_sha)
    if ev_res.exit_code != EXIT_OK:
        errors.extend(ev_res.errors)

    acc_path = arch_path / "acceptance.yaml"
    frozen_inventory: dict[str, dict[str, dict[str, Any]]] | None = None
    if acc_path.is_file():
        loaded = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("frozen_tests"), dict):
            frozen_inventory = loaded["frozen_tests"]
    elif frozen is not None:
        frozen_sha = resolve_rev(repo_root, frozen)
        frozen_inventory = _collect_frozen_inventory(repo_root, config, base_sha, frozen_sha)

    if frozen_inventory is not None:
        errors.extend(_check_frozen_tests(repo_root, head_sha, frozen_inventory))

    data = {
        "archived": str(arch_path),
        "base_sha": base_sha,
        "head_sha": head_sha,
        "evidence": ev_res.status,
    }
    if errors:
        return CommandResult(
            command="archive-check",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    return CommandResult(command="archive-check", status="pass", exit_code=EXIT_OK, data=data)
