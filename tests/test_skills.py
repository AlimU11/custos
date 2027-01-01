"""Independent tests for bundled role skill pack sync, drift detection, and doctor wiring."""

from __future__ import annotations

import subprocess
from pathlib import Path

from custos.cli import EXIT_FAIL, EXIT_OK
from custos.config import load_config
from custos.gate import run_doctor
from custos.skills import (
    SKILL_NAMES,
    inspect_skills_status,
    run_skills_status,
    run_skills_sync,
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "openspec").mkdir()
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(
        '[tool.custos]\nopenspec = true\nskills_target = ".agents/skills"\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


def test_skills_sync_installs_all_8_skills_and_preserves_local_skills(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    local_skill = repo / ".agents" / "skills" / "my-local-skill" / "SKILL.md"
    local_skill.parent.mkdir(parents=True)
    local_skill.write_text("# My Project-Local Skill\n", encoding="utf-8")

    res = run_skills_sync(repo, target=".agents/skills")
    assert res.exit_code == EXIT_OK
    assert len(SKILL_NAMES) == 8
    for name in SKILL_NAMES:
        installed = repo / ".agents" / "skills" / name / "SKILL.md"
        assert installed.is_file()
        assert installed.read_text(encoding="utf-8").strip()

    # Unrelated project-local skill must remain untouched.
    assert local_skill.read_text(encoding="utf-8") == "# My Project-Local Skill\n"

    status = run_skills_status(repo, target=".agents/skills")
    assert status.exit_code == EXIT_OK
    assert status.data["drift"] is False


def test_skills_drift_is_detected_by_status_and_doctor(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    cfg = load_config(repo)

    # Before sync, doctor reports skills drift.
    doc_before = run_doctor(repo, cfg)
    assert doc_before.exit_code == EXIT_FAIL
    assert any(err["code"] == "skills.drift_detected" for err in doc_before.errors)

    # After sync, doctor passes cleanly.
    assert run_skills_sync(repo, target=".agents/skills").exit_code == EXIT_OK
    doc_after = run_doctor(repo, cfg)
    assert doc_after.exit_code == EXIT_OK

    # Modifying a managed skill triggers drift.
    managed = repo / ".agents" / "skills" / "code-review" / "SKILL.md"
    managed.write_text("# Tampered\n", encoding="utf-8")
    info = inspect_skills_status(repo, target=".agents/skills")
    assert info["drift"] is True
    assert "code-review" in info["modified_skills"]

    doc_drifted = run_doctor(repo, cfg)
    assert doc_drifted.exit_code == EXIT_FAIL
    assert any(err["code"] == "skills.drift_detected" for err in doc_drifted.errors)


def test_repo_root_skills_match_bundled_package_skills() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    for name in SKILL_NAMES:
        root_skill = repo_root / "skills" / name / "SKILL.md"
        bundled_skill = repo_root / "src" / "custos" / "bundled_skills" / name / "SKILL.md"
        assert root_skill.is_file(), f"Missing repo skill: {root_skill}"
        assert bundled_skill.is_file(), f"Missing bundled skill: {bundled_skill}"
        assert root_skill.read_text(encoding="utf-8") == bundled_skill.read_text(encoding="utf-8")
