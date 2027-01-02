"""Tests for custos explain and custos init (v0.5.0 Wave 1)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

from custos.cli import main
from custos.config import load_config
from custos.gate import run_plan, run_verify

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp_path: Path, *, extra_pyproject: str = "") -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev Author")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        "[project]\n"
        'name = "demo"\n'
        'version = "0.1.0"\n\n'
        "[tool.custos]\n"
        'runner = "pytest"\n'
        "openspec = false\n"
        f"{extra_pyproject}\n"
        "[tool.custos.risk_floor]\n"
        '"src/**" = "R2"\n'
        '"src/critical/**" = "R3"\n',
        encoding="utf-8",
    )
    (repo / "src").mkdir()
    (repo / "src" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "calc.py").write_text("def count() -> int:\n    return 42\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_baseline.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _prepare_change(repo: Path, change: str) -> Path:
    cdir = repo / "openspec" / "changes" / change
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "proposal.md").write_text(f"# {change}\n", encoding="utf-8")
    return cdir


def test_explain_blocked_with_missing_profile_obligation_and_fixture_rebind(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Explain reports fixture rebinding and missing profile obligation in JSON and text formats."""
    repo, base_sha = _init_repo(
        tmp_path,
        extra_pyproject='profiles_dir = ".custos/profiles"\n',
    )
    _prepare_change(repo, "exp-blocked")
    prof_dir = repo / ".custos" / "profiles"
    prof_dir.mkdir(parents=True)
    (prof_dir / "strict.yaml").write_text(
        "profile: strict\n"
        "extends: pure\n"
        "obligations:\n"
        "  - id: docs\n"
        "    evidence: examples\n",
        encoding="utf-8",
    )
    (repo / "tests" / "conftest.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef reference():\n    return 42\n",
        encoding="utf-8",
    )
    (repo / "tests" / "unit").mkdir()
    (repo / "tests" / "unit" / "test_value.py").write_text(
        "from src.calc import count\n\n"
        "def test_amount(reference):\n"
        "    assert count() == reference\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="exp-blocked",
        base=base_sha,
        profile="strict",
        freeze_dependencies=True,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "calc.py").write_text("def count() -> int:\n    return 0\n", encoding="utf-8")
    (repo / "tests" / "unit" / "conftest.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef reference():\n    return 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "shadow fixture")

    rc_json = main(
        [
            "explain",
            "exp-blocked",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == 1
    assert payload["command"] == "explain"
    assert payload["data"]["accepted"] is False
    sections = payload["data"]["sections"]
    assert sections["frozen_plan"]["status"] == "FAIL"
    assert any(
        item["code"] == "plan.frozen_dependency_rebound"
        for item in sections["frozen_plan"]["rebound_dependencies"]
    )
    obs = sections["obligations"]
    docs_ob = next(o for o in obs if o["obligation"] == "profile:docs (examples)")
    assert docs_ob["status"] == "WAIT"
    assert "hygiene" in docs_ob["hint"]
    assert payload["data"]["next_actions"]

    rc_text = main(
        [
            "explain",
            "exp-blocked",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--format",
            "text",
        ]
    )
    text_out = capsys.readouterr().out
    assert rc_text == 1
    assert "BLOCKED" in text_out
    assert "tests/conftest.py::reference" in text_out
    assert "tests/unit/conftest.py::reference" in text_out
    assert "profile:docs (examples)" in text_out


def test_explain_passes_when_all_obligations_satisfied(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Explain exits 0 and renders ACCEPTED when all obligations pass."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "exp-pass")
    (repo / "tests" / "test_feature.py").write_text(
        "from src.calc import count\n\ndef test_count():\n    assert count() == 42\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="exp-pass",
        base=base_sha,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    receipt = str(tmp_path / "verify.json")
    ver = run_verify(
        repo,
        cfg,
        change="exp-pass",
        base=base_sha,
        frozen=plan_sha,
        runner_python=sys.executable,
        write_receipt=receipt,
    )
    assert ver.exit_code == 0, ver.errors

    rc = main(
        [
            "explain",
            "exp-pass",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            receipt,
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert payload["data"]["accepted"] is True
    assert payload["data"]["next_actions"] == []

    rc_text = main(
        [
            "explain",
            "exp-pass",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            receipt,
            "--format",
            "text",
        ]
    )
    text_out = capsys.readouterr().out
    assert rc_text == 0
    assert "ACCEPTED" in text_out
    assert "PASS" in text_out


def test_explain_r3_missing_review_shows_review_section_and_hint(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Explain highlights missing R3 review verdict and suggests providing --review."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "exp-r3")
    (repo / "src" / "critical").mkdir()
    (repo / "src" / "critical" / "core.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "tests" / "test_core.py").write_text(
        "from src.critical.core import X\n\ndef test_x():\n    assert X == 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "r3 expectations")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="exp-r3",
        base=base_sha,
        declared_tier="R3",
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    rc = main(
        [
            "explain",
            "exp-r3",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert payload["data"]["effective_tier"] == "R3"
    assert payload["data"]["sections"]["review"]["status"] == "FAIL"
    assert any("review" in action.lower() for action in payload["data"]["next_actions"])


def test_init_scaffolds_pyproject_and_is_idempotent(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Init appends [tool.custos] once and skips on repeat runs without --force."""
    repo = tmp_path / "fresh"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "fresh"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )

    rc1 = main(["init", "--repo", str(repo)])
    out1 = json.loads(capsys.readouterr().out)
    assert rc1 == 0
    assert out1["data"]["pyproject_updated"] is True
    assert out1["data"]["already_configured"] is False
    cfg = load_config(repo)
    assert cfg.runner == "pytest"

    before = (repo / "pyproject.toml").read_text(encoding="utf-8")
    rc2 = main(["init", "--repo", str(repo)])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 0
    assert out2["data"]["pyproject_updated"] is False
    assert out2["data"]["already_configured"] is True
    assert (repo / "pyproject.toml").read_text(encoding="utf-8") == before


def test_init_sync_skills_and_openspec(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Init --openspec --sync-skills creates OpenSpec dirs and syncs role skills."""
    repo = tmp_path / "with_os"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "with-os"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )

    rc = main(["init", "--repo", str(repo), "--openspec", "--sync-skills"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert (repo / "openspec" / "specs").is_dir()
    assert (repo / "openspec" / "changes").is_dir()
    assert (repo / ".agents" / "skills" / ".custos-skills-manifest.json").is_file()
    cfg = load_config(repo)
    assert cfg.openspec is True
    assert out["data"]["skills"]["updated"] is True


def test_init_creates_pyproject_when_missing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Init creates a minimal pyproject.toml when none exists."""
    repo = tmp_path / "empty_dir"
    repo.mkdir()

    rc = main(["init", "--repo", str(repo)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["data"]["pyproject_updated"] is True
    assert (repo / "pyproject.toml").is_file()
    assert "[tool.custos]" in (repo / "pyproject.toml").read_text(encoding="utf-8")
    cfg = load_config(repo)
    assert cfg.runner == "pytest"
