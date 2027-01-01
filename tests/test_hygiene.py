"""Independent tests for hygiene checks (NumPy docstrings, leaks, wheel, examples, tach)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from custos.cli import EXIT_FAIL, EXIT_OK
from custos.config import CustosConfig, HygieneConfig
from custos.hygiene import (
    check_docs_examples,
    check_forbidden_patterns,
    check_numpy_docstrings,
    run_hygiene,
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


def test_numpy_docstrings_accepts_valid_and_rejects_missing_or_incomplete(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "demo"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Demo package."""\n', encoding="utf-8")
    (pkg / "good.py").write_text(
        '"""Good module."""\n\n'
        "from dataclasses import dataclass\n\n"
        "@dataclass(frozen=True)\n"
        "class Item:\n"
        '    """Represent an item.\n\n'
        "    Attributes\n"
        "    ----------\n"
        "    name : str\n"
        "        Item name.\n"
        '    """\n\n'
        "    name: str\n\n"
        "def compute(x: int) -> int:\n"
        '    """Double an integer.\n\n'
        "    Parameters\n"
        "    ----------\n"
        "    x : int\n"
        "        Input integer.\n\n"
        "    Returns\n"
        "    -------\n"
        "    int\n"
        "        Doubled value.\n"
        '    """\n'
        "    return x * 2\n",
        encoding="utf-8",
    )
    assert check_numpy_docstrings(tmp_path, ("src",)) == []

    (pkg / "bad.py").write_text(
        "def undocumented(x: int) -> int:\n"
        "    return x\n\n"
        "def missing_params(x: int) -> int:\n"
        '    """Short summary without Parameters section."""\n'
        "    return x\n",
        encoding="utf-8",
    )
    violations = check_numpy_docstrings(tmp_path, ("src",))
    symbols = {v["symbol"] for v in violations}
    assert "bad" in symbols
    assert "bad.undocumented" in symbols
    assert "bad.missing_params" in symbols


def test_forbidden_patterns_detects_leak_in_tracked_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "notes.txt").write_text("clean text\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "clean")
    assert check_forbidden_patterns(repo, (r"SECRET_[0-9]+",)) == []

    (repo / "leak.txt").write_text("token = SECRET_12345\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "leak")
    leaks = check_forbidden_patterns(repo, (r"SECRET_[0-9]+",))
    assert len(leaks) == 1
    assert leaks[0]["path"] == "leak.txt"


def test_docs_examples_executes_python_blocks_and_flags_failures(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(
        "# Demo\n\n"
        "```python\n"
        "assert 2 + 2 == 4\n"
        "```\n\n"
        "```console\n"
        "not python at all\n"
        "```\n",
        encoding="utf-8",
    )
    assert check_docs_examples(tmp_path, ("README.md",)) == []

    broken = tmp_path / "BROKEN.md"
    broken.write_text(
        "# Broken\n\n"
        "```python\n"
        "raise ValueError('boom')\n"
        "```\n",
        encoding="utf-8",
    )
    failures = check_docs_examples(tmp_path, ("BROKEN.md",))
    assert len(failures) == 1
    assert failures[0]["code"] == "hygiene.docs_example_failed"


def test_run_hygiene_combines_requested_checks(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "sample"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""Sample package."""\n', encoding="utf-8")

    cfg = CustosConfig(hygiene=HygieneConfig(docstrings="numpy", source_paths=("src",)))
    ok = run_hygiene(tmp_path, cfg, docs=True)
    assert ok.exit_code == EXIT_OK

    (pkg / "oops.py").write_text("def f(a):\n    return a\n", encoding="utf-8")
    fail = run_hygiene(tmp_path, cfg, docs=True)
    assert fail.exit_code == EXIT_FAIL
