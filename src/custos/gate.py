"""Risk-gated OpenSpec verification engine (doctor, tier, plan, verify, archive-check)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from collections.abc import Sequence

from custos import __version__
from custos._git import (
    GitError,
    is_ancestor,
    list_changed_files,
    list_changed_status,
    repo_toplevel,
    require_clean_checkout,
    resolve_rev,
    run_git,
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
_SCENARIO_HEADING_RE = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
_DELTA_SECTION_RE = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements\s*$")
_TIER_R2_RANK = 2
_TIER_R3_RANK = 3
_TIER_R4_RANK = 4


def _inspect_custos_runtime() -> dict[str, Any]:
    """Return runtime provenance for the running ``custos`` installation without absolute paths."""
    pkg_src = Path(__file__).resolve()
    repo_candidate = pkg_src.parents[2] if len(pkg_src.parents) >= 3 else None  # noqa: PLR2004
    if repo_candidate is not None and (repo_candidate / ".git").exists():
        try:
            short_sha = run_git(repo_candidate, "rev-parse", "--short=12", "HEAD").strip()
            dirty = bool(run_git(repo_candidate, "status", "--porcelain").strip())
        except GitError:
            return {
                "version": __version__,
                "editable": True,
                "git_sha": None,
                "dirty": None,
            }
        return {
            "version": __version__,
            "editable": True,
            "git_sha": short_sha or None,
            "dirty": dirty,
        }
    return {
        "version": __version__,
        "editable": False,
        "git_sha": None,
        "dirty": None,
    }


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
        "custos": _inspect_custos_runtime(),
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
        frozen_inventory = _collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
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
    """Resolve the Python interpreter used to run target repository tests.

    Preserves symlinks (via ``os.path.abspath`` rather than ``Path.resolve``)
    so POSIX virtual environments locate ``pyvenv.cfg`` via ``argv[0]``.
    """
    explicit = override or config.runner_python
    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        normalized = Path(os.path.abspath(candidate))  # noqa: PTH100
        if not normalized.is_file():
            return None, f"Configured runner_python not found: {normalized}"
        return normalized, None

    for rel in (Path(".venv/Scripts/python.exe"), Path(".venv/bin/python")):
        venv_py = repo_root / rel
        if venv_py.is_file():
            return Path(os.path.abspath(venv_py)), None  # noqa: PTH100

    return Path(os.path.abspath(sys.executable)), None  # noqa: PTH100


def _resolve_trusted_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    *,
    base_sha: str,
    head_sha: str,
    acceptance_doc: dict[str, Any] | None,
    frozen_arg: str | None,
) -> tuple[dict[str, dict[str, dict[str, Any]]] | None, str | None, list[dict[str, Any]], bool]:
    """Reconstruct frozen test inventory from Git objects at PLAN and check ancestry/tampering."""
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
        trusted_inventory = _collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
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


def _parse_junit_outcomes(junit_xml_path: Path) -> list[tuple[str, str, str]]:
    """Parse pytest JUnit XML into ``(classname, base_test_name, outcome)`` tuples."""
    if not junit_xml_path.is_file():
        return []
    tree = ET.parse(junit_xml_path)  # noqa: S314
    root = tree.getroot()
    outcomes: list[tuple[str, str, str]] = []
    for case in root.iter("testcase"):
        classname = case.attrib.get("classname", "")
        raw_name = case.attrib.get("name", "")
        base_name = raw_name.split("[", 1)[0]
        if case.find("skipped") is not None:
            outcome = "skipped"
        elif case.find("failure") is not None or case.find("error") is not None:
            outcome = "failed"
        else:
            outcome = "passed"
        outcomes.append((classname, base_name, outcome))
    return outcomes


def _check_frozen_tests_executed(
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    junit_outcomes: list[tuple[str, str, str]],
) -> list[dict[str, Any]]:
    """Verify every frozen ``test_*`` executed and was neither skipped nor uncollected."""
    violations: list[dict[str, Any]] = []
    for rel_path, frozen_tests in sorted(frozen_inventory.items()):
        mod_path = rel_path.removesuffix(".py").replace("/", ".")
        for test_name in sorted(frozen_tests):
            if "." in test_name:
                cls_name, fn_name = test_name.split(".", 1)
                exact_cls = f"{mod_path}.{cls_name}"
            else:
                fn_name = test_name
                exact_cls = mod_path

            matched = [
                outcome
                for classname, base_name, outcome in junit_outcomes
                if base_name == fn_name and classname == exact_cls
            ]
            if not matched:
                violations.append(
                    {
                        "code": "tests.frozen_not_executed",
                        "path": rel_path,
                        "test": test_name,
                        "outcome": "not_collected",
                        "message": (
                            f"Frozen test {rel_path}::{test_name} was not collected by pytest."
                        ),
                    }
                )
            elif any(outcome == "skipped" for outcome in matched):
                violations.append(
                    {
                        "code": "tests.frozen_not_executed",
                        "path": rel_path,
                        "test": test_name,
                        "outcome": "skipped",
                        "message": f"Frozen test {rel_path}::{test_name} was skipped at runtime.",
                    }
                )
    return violations


def _run_test_runner(
    repo_root: Path,
    runner: str,
    python_exe: Path,
) -> tuple[bool, str, list[tuple[str, str, str]] | None]:
    """Execute the configured test runner subprocess (``pytest`` or ``unittest``)."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    if runner == "pytest":
        with tempfile.TemporaryDirectory(prefix="custos-junit-") as tmp_dir:
            junit_path = Path(tmp_dir) / "junit.xml"
            cmd = [
                str(python_exe),
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--rootdir={repo_root}",
                f"--junitxml={junit_path}",
            ]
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
            outcomes = _parse_junit_outcomes(junit_path)
            return proc.returncode == 0, output, outcomes

    cmd = [str(python_exe), "-m", "unittest", "discover", "-s", "tests"]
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
    return proc.returncode == 0, output, None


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
    write_receipt: str | None = None,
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
        Verification stage (``"local"``, ``"stand"``, or ``"all"``).
    review_path : str or None, default=None
        Path to SHA-bound ``review.json`` required for ``R3+``.
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier.
    runner_python : str or None, default=None
        Optional Python interpreter path overriding ``[tool.custos].runner_python``.
    write_receipt : str or None, default=None
        Optional file path where a SHA-bound JSON receipt will be written.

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
    run_local = stage in ("local", "all")
    run_stand = stage in ("stand", "all")
    junit_outcomes: list[tuple[str, str, str]] | None = None

    if rank >= 1:
        ev_res = run_evidence(repo_root, config, base=base_sha, head=head_sha)
        checks["evidence"] = ev_res.status
        if ev_res.exit_code != EXIT_OK:
            errors.extend(ev_res.errors)

        if run_local:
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

            tests_ok, test_output, junit_outcomes = _run_test_runner(
                repo_root, config.runner, python_exe
            )
            local_report = {
                "runner": config.runner,
                "python": str(python_exe),
                "passed": tests_ok,
            }
            checks["tests"] = local_report
            checks["local"] = local_report
            if not tests_ok:
                errors.append(
                    {
                        "code": "tests.failed",
                        "message": f"Test runner '{config.runner}' failed.",
                        "details": test_output[-1000:],
                    }
                )

    if rank >= _TIER_R2_RANK:
        frozen_inventory, _plan_sha, plan_errors, is_plan_tool_error = (
            _resolve_trusted_frozen_inventory(
                repo_root,
                config,
                base_sha=base_sha,
                head_sha=head_sha,
                acceptance_doc=acceptance_doc,
                frozen_arg=frozen,
            )
        )
        if is_plan_tool_error:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                },
                errors=tuple(plan_errors),
            )
        errors.extend(plan_errors)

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
            frozen_count = sum(len(tests) for tests in frozen_inventory.values())
            raw_reason = (
                acceptance_doc.get("allow_empty_reason") if acceptance_doc is not None else None
            )
            has_empty_reason = isinstance(raw_reason, str) and bool(raw_reason.strip())
            if frozen_count == 0 and not has_empty_reason:
                errors.append(
                    {
                        "code": "plan.empty_frozen_tests",
                        "message": (
                            "R2+ verification requires at least one frozen test_* function "
                            "(or an explicit allow_empty_reason in acceptance.yaml)."
                        ),
                    }
                )
            freeze_violations = _check_frozen_tests(repo_root, head_sha, frozen_inventory)
            checks["frozen_tests"] = "fail" if freeze_violations or plan_errors else "pass"
            errors.extend(freeze_violations)
            if junit_outcomes is not None and frozen_count > 0:
                exec_violations = _check_frozen_tests_executed(frozen_inventory, junit_outcomes)
                checks["frozen_tests_executed"] = "fail" if exec_violations else "pass"
                errors.extend(exec_violations)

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

    if run_stand:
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
                            f"verify --stage {stage} requires [tool.custos].stand_commands "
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

    remaining_obligations: list[str] = []
    if rank >= 1 and not run_local:
        remaining_obligations.append("stage:local")
    if rank >= _TIER_R3_RANK:
        if not run_stand:
            remaining_obligations.append("stage:stand")
        remaining_obligations.append("mutate")
    if rank >= _TIER_R4_RANK:
        remaining_obligations.append("dual_run")

    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "stage": stage,
        "verification_scope": f"stage:{stage}",
        "remaining_obligations": remaining_obligations,
        "dual_run_required": rank >= _TIER_R4_RANK,
        "checks": checks,
    }

    if errors:
        result = CommandResult(
            command="verify",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    else:
        result = CommandResult(command="verify", status="pass", exit_code=EXIT_OK, data=data)

    if write_receipt is not None:
        receipt_path = Path(write_receipt)
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_payload = {
            "schema_version": 1,
            "kind": "verify",
            "stage": stage,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "effective_tier": effective_tier,
            "status": result.status,
            "exit_code": result.exit_code,
            "checks": checks,
        }
        receipt_path.write_text(
            json.dumps(receipt_payload, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    return result


def _collect_receipt_files(
    receipt_paths: Sequence[str],
    receipt_dir: str | None,
) -> list[Path]:
    """Collect explicit receipt file paths and any ``*.json`` files in ``receipt_dir``."""
    files = [Path(p) for p in receipt_paths]
    if receipt_dir is not None:
        rdir = Path(receipt_dir)
        if rdir.is_dir():
            files.extend(sorted(rdir.glob("*.json")))
    return files


def run_accept(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str | None = None,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
    review_path: str | None = None,
    declared_tier: str | None = None,
    receipt_paths: Sequence[str] = (),
    receipt_dir: str | None = None,
) -> CommandResult:
    """Verify all SHA-bound obligations for a change across ``base..head`` and emit final verdict.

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
        Optional ``PLAN`` commit SHA for frozen test verification.
    review_path : str or None, default=None
        Path to SHA-bound ``review.json`` required for ``R3+``.
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier.
    receipt_paths : Sequence[str], default=()
        Explicit paths to SHA-bound JSON stage receipts.
    receipt_dir : str or None, default=None
        Optional directory containing ``*.json`` stage receipts.

    Returns
    -------
    CommandResult
        Structured acceptance verdict with ``accepted: true|false`` and exit
        code ``0``, ``1``, or ``2``.
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changed = list_changed_files(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="accept",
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
                    command="accept",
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
            command="accept",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "floor_tier": exc.floor,
                "declared_tier": exc.declared,
                "accepted": False,
            },
            errors=({"code": exc.code, "message": str(exc)},),
        )

    rank = tier_rank(effective_tier)
    errors: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}

    if rank >= _TIER_R2_RANK:
        frozen_inventory, _plan_sha, plan_errors, is_plan_tool_error = (
            _resolve_trusted_frozen_inventory(
                repo_root,
                config,
                base_sha=base_sha,
                head_sha=head_sha,
                acceptance_doc=acceptance_doc,
                frozen_arg=frozen,
            )
        )
        if is_plan_tool_error:
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "accepted": False,
                },
                errors=tuple(plan_errors),
            )
        errors.extend(plan_errors)
        if frozen_inventory is None:
            errors.append(
                {
                    "code": "plan.acceptance_missing",
                    "message": (
                        "R2+ acceptance requires a frozen PLAN (acceptance.yaml or --frozen SHA)."
                    ),
                }
            )
        else:
            freeze_violations = _check_frozen_tests(repo_root, head_sha, frozen_inventory)
            checks["frozen_tests"] = "fail" if freeze_violations or plan_errors else "pass"
            errors.extend(freeze_violations)

    if rank >= _TIER_R3_RANK:
        review_doc, review_errors, is_tool_error = _verify_review_verdict(
            review_path, base_sha=base_sha, head_sha=head_sha
        )
        checks["review"] = "pass" if not review_errors else "fail"
        if is_tool_error:
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "accepted": False,
                },
                errors=tuple(review_errors),
            )
        errors.extend(review_errors)
        if review_doc is not None:
            checks["review_verdict"] = review_doc.get("verdict")

    satisfied: set[str] = set()
    for rpath in _collect_receipt_files(receipt_paths, receipt_dir):
        if not rpath.is_file():
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={"receipt": str(rpath), "accepted": False},
                errors=(
                    {
                        "code": "accept.receipt_missing",
                        "message": f"Receipt file not found: {rpath}",
                    },
                ),
            )
        try:
            doc = json.loads(rpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={"receipt": str(rpath), "accepted": False},
                errors=({"code": "accept.receipt_invalid", "message": str(exc)},),
            )
        if not isinstance(doc, dict):
            errors.append(
                {
                    "code": "accept.receipt_invalid",
                    "message": f"Receipt must be a JSON object: {rpath}",
                }
            )
            continue

        rcpt_head = doc.get("head_sha")
        rcpt_base = doc.get("base_sha")
        if rcpt_head != head_sha or (rcpt_base is not None and rcpt_base != base_sha):
            errors.append(
                {
                    "code": "accept.receipt_sha_mismatch",
                    "receipt": str(rpath),
                    "message": (
                        f"Receipt {rpath} SHA does not match BASE..HEAD "
                        f"({base_sha[:8]}..{head_sha[:8]})."
                    ),
                }
            )
            continue

        if doc.get("status") != "pass" or doc.get("exit_code") != EXIT_OK:
            errors.append(
                {
                    "code": "accept.receipt_failed",
                    "receipt": str(rpath),
                    "message": f"Receipt {rpath} did not pass (status={doc.get('status')!r}).",
                }
            )
            continue

        kind = doc.get("kind")
        if kind == "verify":
            rcpt_stage = doc.get("stage")
            if rcpt_stage == "local":
                satisfied.add("stage:local")
            elif rcpt_stage == "stand":
                satisfied.add("stage:stand")
            elif rcpt_stage == "all":
                satisfied.add("stage:local")
                satisfied.add("stage:stand")
        elif kind == "mutate":
            satisfied.add("mutate")
        elif kind == "dual_run":
            satisfied.add("dual_run")

    required_obligations: list[str] = []
    if rank >= 1:
        required_obligations.append("stage:local")
    if rank >= _TIER_R3_RANK:
        required_obligations.extend(["stage:stand", "mutate"])
    if rank >= _TIER_R4_RANK:
        required_obligations.append("dual_run")

    missing_obligations = [ob for ob in required_obligations if ob not in satisfied]
    errors.extend(
        {
            "code": "accept.missing_obligation",
            "obligation": ob,
            "message": (
                f"Missing passing SHA-bound receipt for required {effective_tier} "
                f"obligation '{ob}'."
            ),
        }
        for ob in missing_obligations
    )

    accepted = not errors
    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "accepted": accepted,
        "required_obligations": required_obligations,
        "satisfied_obligations": sorted(satisfied),
        "missing_obligations": missing_obligations,
        "checks": checks,
    }
    if not accepted:
        return CommandResult(
            command="accept",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    return CommandResult(command="accept", status="pass", exit_code=EXIT_OK, data=data)


def _extract_delta_scenarios(spec_text: str) -> list[str]:
    """Extract ``#### Scenario:`` names under ADDED or MODIFIED Requirements sections."""
    active_section: str | None = None
    scenarios: list[str] = []
    for line in spec_text.splitlines():
        sec_match = _DELTA_SECTION_RE.match(line.strip())
        if sec_match is not None:
            active_section = sec_match.group(1)
            continue
        if line.startswith("## "):
            active_section = None
            continue
        if active_section in ("ADDED", "MODIFIED"):
            scen_match = _SCENARIO_HEADING_RE.match(line.strip())
            if scen_match is not None:
                scenarios.append(scen_match.group(1))
    return scenarios


def _extract_all_scenarios(spec_text: str) -> set[str]:
    """Extract all ``#### Scenario:`` names from a main OpenSpec specification."""
    return {
        m.group(1)
        for line in spec_text.splitlines()
        if (m := _SCENARIO_HEADING_RE.match(line.strip())) is not None
    }


def _has_placeholder_purpose(spec_text: str) -> bool:
    """Return True if a main OpenSpec specification has an empty or ``TBD`` Purpose section."""
    in_purpose = False
    purpose_lines: list[str] = []
    for line in spec_text.splitlines():
        stripped = line.strip()
        if stripped == "## Purpose":
            in_purpose = True
            continue
        if in_purpose and stripped.startswith("## "):
            break
        if in_purpose and stripped:
            purpose_lines.append(stripped)
    if not in_purpose:
        return False
    if not purpose_lines:
        return True
    first = purpose_lines[0].upper()
    return first == "TBD" or first.startswith(("TBD ", "TBD-", "TBD:", "TBD."))


def _check_archived_delta_scenarios(repo_root: Path, arch_path: Path) -> list[dict[str, Any]]:
    """Verify every ADDED/MODIFIED delta scenario exists in ``openspec/specs/``."""
    specs_dir = arch_path / "specs"
    if not specs_dir.is_dir():
        return []
    violations: list[dict[str, Any]] = []
    for delta_file in sorted(specs_dir.rglob("spec.md")):
        rel_spec = delta_file.relative_to(specs_dir)
        expected = _extract_delta_scenarios(delta_file.read_text(encoding="utf-8"))
        if not expected:
            continue
        main_spec = repo_root / "openspec" / "specs" / rel_spec
        if not main_spec.is_file():
            violations.append(
                {
                    "code": "archive.scenario_lost",
                    "capability": rel_spec.parent.as_posix(),
                    "message": (
                        f"Main spec missing for archived delta {rel_spec.as_posix()}: "
                        f"lost scenarios {expected}."
                    ),
                }
            )
            continue
        main_text = main_spec.read_text(encoding="utf-8")
        if _has_placeholder_purpose(main_text):
            violations.append(
                {
                    "code": "archive.purpose_placeholder",
                    "capability": rel_spec.parent.as_posix(),
                    "message": (
                        f"Main spec openspec/specs/{rel_spec.as_posix()} still contains an "
                        "empty or TBD Purpose placeholder; fill it before strict validation."
                    ),
                }
            )
        present = _extract_all_scenarios(main_text)
        violations.extend(
            {
                "code": "archive.scenario_lost",
                "capability": rel_spec.parent.as_posix(),
                "scenario": scenario,
                "message": (
                    f"Archived delta scenario '{scenario}' is missing from "
                    f"openspec/specs/{rel_spec.as_posix()}."
                ),
            }
            for scenario in expected
            if scenario not in present
        )
    return violations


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
    arch_acceptance_doc: dict[str, Any] | None = None
    if acc_path.is_file():
        loaded = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            arch_acceptance_doc = loaded

    if arch_acceptance_doc is not None or frozen is not None:
        frozen_inventory, _plan_sha, plan_errors, is_plan_tool_error = (
            _resolve_trusted_frozen_inventory(
                repo_root,
                config,
                base_sha=base_sha,
                head_sha=head_sha,
                acceptance_doc=arch_acceptance_doc,
                frozen_arg=frozen,
            )
        )
        if is_plan_tool_error:
            return CommandResult(
                command="archive-check",
                status="error",
                exit_code=EXIT_ERROR,
                data={"archived": str(arch_path), "base_sha": base_sha, "head_sha": head_sha},
                errors=tuple(plan_errors),
            )
        errors.extend(plan_errors)
        if frozen_inventory is not None:
            errors.extend(_check_frozen_tests(repo_root, head_sha, frozen_inventory))

    errors.extend(_check_archived_delta_scenarios(repo_root, arch_path))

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
