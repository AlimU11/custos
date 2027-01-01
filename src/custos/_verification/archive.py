"""Archived OpenSpec change verification (tasks, evidence, frozen tests, delta scenarios)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from custos._adapters.openspec import check_archived_delta_scenarios
from custos._contracts.traceability import validate_archived_traceability
from custos._git import GitError, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.planning import check_frozen_tests, resolve_trusted_frozen_inventory
from custos.evidence import run_evidence

if TYPE_CHECKING:
    from custos.config import CustosConfig

_UNCHECKED_TASK_RE = re.compile(r"^\s*[-*]\s+\[\s\]", re.MULTILINE)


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
            resolve_trusted_frozen_inventory(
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
            errors.extend(check_frozen_tests(repo_root, head_sha, frozen_inventory))

    errors.extend(check_archived_delta_scenarios(repo_root, arch_path))
    if arch_acceptance_doc is not None and isinstance(
        arch_acceptance_doc.get("requirements"), dict
    ):
        errors.extend(validate_archived_traceability(repo_root, arch_acceptance_doc))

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
