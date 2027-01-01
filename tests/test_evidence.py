"""Independent tests for non-importing AST evidence review (pytest and unittest)."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK
from custos.config import CustosConfig
from custos.evidence import analyze_python_source, diff_file_summaries, run_evidence

if TYPE_CHECKING:
    from pathlib import Path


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
    return repo


def test_analyze_python_source_tracks_pytest_and_unittest_without_importing() -> None:
    source = """
import nonexistent_dangerous_module
raise RuntimeError("must never be executed")

import pytest
import unittest
from unittest.mock import MagicMock

@pytest.mark.xfail(reason="known")
def test_alpha(monkeypatch):
    assert 1 + 1 == 2
    with pytest.raises(ValueError):
        int("x")

class TestBeta(unittest.TestCase):
    @unittest.skip("skip me")
    def test_gamma(self):
        m = MagicMock()
        self.assertEqual(m.x, m.x)
"""
    summary = analyze_python_source(source)
    assert summary.total_tests == 2
    assert summary.total_assertions == 3
    assert "test_alpha" in summary.tests
    assert "TestBeta.test_gamma" in summary.tests
    assert "xfail" in summary.tests["test_alpha"].suppressions
    assert "monkeypatch" in summary.tests["test_alpha"].doubles
    assert "skip" in summary.tests["TestBeta.test_gamma"].suppressions
    assert "MagicMock" in summary.tests["TestBeta.test_gamma"].doubles


def test_diff_file_summaries_flags_assertion_body_weakening_with_same_count() -> None:
    before = analyze_python_source(
        """
def test_exact():
    x = 5
    assert x == 5
"""
    )
    after = analyze_python_source(
        """
def test_exact():
    x = 5
    assert x >= 0
"""
    )
    diff = diff_file_summaries(before, after)
    assert diff["removed_assertions"] == 0
    assert diff["modified_assertion_bodies"] == ["test_exact"]
    assert diff["weakened"] is True


def test_evidence_passes_when_only_new_test_file_added(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    (repo / "tests" / "test_new.py").write_text(
        "def test_ok():\n    assert 2 * 2 == 4\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add test")

    res = run_evidence(repo, CustosConfig(), base=base)
    assert res.exit_code == EXIT_OK
    assert res.status == "pass"
    assert res.data["new"]["tests/test_new.py"]["total_tests"] == 1
    assert res.data["new"]["tests/test_new.py"]["total_assertions"] == 1


def test_evidence_flags_semantic_weakening_suppression_and_double_in_git_history(
    tmp_path: Path,
) -> None:
    repo = _init_repo(tmp_path)
    (repo / "tests").mkdir()
    test_file = repo / "tests" / "test_core.py"
    test_file.write_text(
        "def test_value():\n    x = 5\n    assert x == 5\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")

    test_file.write_text(
        "import pytest\n"
        "from unittest.mock import patch\n"
        "@pytest.mark.skip(reason='later')\n"
        "def test_value():\n"
        "    with patch('os.getcwd'):\n"
        "        x = 5\n"
        "        assert x >= 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "weaken test")

    res = run_evidence(repo, CustosConfig(), base=base)
    assert res.exit_code == EXIT_FAIL
    assert res.status == "fail"
    file_diff = res.data["modified"]["tests/test_core.py"]
    assert "test_value" in file_diff["modified_assertion_bodies"]
    assert file_diff["added_suppressions"]
    assert file_diff["added_doubles"]


def test_evidence_rejects_dirty_checkout(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "README.md").write_text("# Dirty\n", encoding="utf-8")
    res = run_evidence(repo, CustosConfig(), base=base)
    assert res.exit_code == EXIT_ERROR
    assert res.errors[0]["code"] == "git.dirty_checkout"
