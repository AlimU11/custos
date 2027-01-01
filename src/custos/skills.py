"""Bundled role skill pack synchronization and drift detection."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Any

from custos import __version__
from custos._result import EXIT_FAIL, EXIT_OK, CommandResult

SKILL_NAMES: tuple[str, ...] = (
    "architecture-audit",
    "api-design",
    "api-audit",
    "change-workflow",
    "systematic-debugging",
    "spec-compliance",
    "code-review",
    "release-audit",
)

MANIFEST_FILENAME: str = ".custos-skills-manifest.json"


def _sha256_text(text: str) -> str:
    """Return a normalized SHA-256 hex digest for UTF-8 skill content."""
    normalized = text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def load_bundled_skill(name: str) -> str:
    """Read a bundled ``SKILL.md`` document by role name.

    Parameters
    ----------
    name : str
        One of the 8 bundled skill names in ``SKILL_NAMES``.

    Returns
    -------
    str
        UTF-8 markdown content of the requested skill.

    Raises
    ------
    ValueError
        If ``name`` is not a recognized bundled skill name.
    """
    if name not in SKILL_NAMES:
        raise ValueError(
            f"Unknown bundled skill {name!r}; expected one of {', '.join(SKILL_NAMES)}."
        )
    return (
        resources.files("custos.bundled_skills")
        .joinpath(name)
        .joinpath("SKILL.md")
        .read_text(encoding="utf-8")
    )


def inspect_skills_status(repo_root: Path, *, target: str = ".agents/skills") -> dict[str, Any]:
    """Inspect synchronization status and version/content drift for bundled skills.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    target : str, default=".agents/skills"
        Relative or absolute directory containing synced skills.

    Returns
    -------
    dict[str, Any]
        Structured status dictionary including ``drift``, ``status``,
        ``missing_skills``, ``modified_skills``, ``installed_version``, and
        ``current_version``.
    """
    target_dir = Path(target)
    if not target_dir.is_absolute():
        target_dir = repo_root / target_dir

    manifest_path = target_dir / MANIFEST_FILENAME
    installed_version: str | None = None
    manifest_missing = not manifest_path.is_file()
    if not manifest_missing:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(manifest, dict):
                raw_ver = manifest.get("custos_version")
                if isinstance(raw_ver, str):
                    installed_version = raw_ver
        except (OSError, json.JSONDecodeError):
            manifest_missing = True

    missing_skills: list[str] = []
    modified_skills: list[str] = []
    for name in SKILL_NAMES:
        dest = target_dir / name / "SKILL.md"
        if not dest.is_file():
            missing_skills.append(name)
            continue
        expected_hash = _sha256_text(load_bundled_skill(name))
        actual_hash = _sha256_text(dest.read_text(encoding="utf-8"))
        if actual_hash != expected_hash:
            modified_skills.append(name)

    version_drift = installed_version != __version__
    if (manifest_missing and len(missing_skills) == len(SKILL_NAMES)) or missing_skills:
        state = "missing"
    elif modified_skills:
        state = "modified"
    elif version_drift:
        state = "version_behind"
    else:
        state = "synced"

    content_drift = bool(missing_skills or modified_skills)
    return {
        "target": str(target_dir),
        "status": state,
        "drift": content_drift,
        "content_drift": content_drift,
        "version_drift": version_drift,
        "installed_version": installed_version,
        "current_version": __version__,
        "managed_skills": list(SKILL_NAMES),
        "missing_skills": missing_skills,
        "modified_skills": modified_skills,
    }


def run_skills_sync(
    repo_root: Path,
    *,
    target: str = ".agents/skills",
    force: bool = False,
) -> CommandResult:
    """Install or update bundled role skills into ``target`` without touching local skills.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    target : str, default=".agents/skills"
        Relative or absolute directory where managed skills will be written.
    force : bool, default=False
        When ``True``, rewrite all skill files and the manifest even if skill
        content hashes already match.

    Returns
    -------
    CommandResult
        Structured sync result with exit code ``0``.
    """
    target_dir = Path(target)
    if not target_dir.is_absolute():
        target_dir = repo_root / target_dir
    target_dir.mkdir(parents=True, exist_ok=True)

    checksums: dict[str, str] = {}
    written_skills: list[str] = []
    for name in SKILL_NAMES:
        content = load_bundled_skill(name)
        expected_hash = _sha256_text(content)
        checksums[name] = expected_hash
        skill_dir = target_dir / name
        dest = skill_dir / "SKILL.md"
        needs_write = force or not dest.is_file() or _sha256_text(
            dest.read_text(encoding="utf-8")
        ) != expected_hash
        if needs_write:
            skill_dir.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            written_skills.append(name)

    manifest_path = target_dir / MANIFEST_FILENAME
    manifest_missing = not manifest_path.is_file()
    updated = bool(written_skills or manifest_missing or force)
    if updated:
        manifest = {
            "custos_version": __version__,
            "skills": checksums,
        }
        manifest_path.write_text(
            json.dumps(manifest, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )

    return CommandResult(
        command="skills",
        status="pass",
        exit_code=EXIT_OK,
        data={
            "action": "sync",
            "target": str(target_dir),
            "version": __version__,
            "updated": updated,
            "written_skills": written_skills,
            "synced_skills": list(SKILL_NAMES),
        },
    )


def run_skills_status(repo_root: Path, *, target: str = ".agents/skills") -> CommandResult:
    """Report synchronization status and drift for bundled role skills.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    target : str, default=".agents/skills"
        Relative or absolute directory containing synced skills.

    Returns
    -------
    CommandResult
        Structured status report with exit code ``0`` when synced or ``1`` on drift.
    """
    info = inspect_skills_status(repo_root, target=target)
    if info["drift"]:
        return CommandResult(
            command="skills",
            status="fail",
            exit_code=EXIT_FAIL,
            data=info,
            errors=(
                {
                    "code": "skills.drift_detected",
                    "message": f"Skill pack in {info['target']} has status '{info['status']}'.",
                },
            ),
        )
    return CommandResult(command="skills", status="pass", exit_code=EXIT_OK, data=info)
