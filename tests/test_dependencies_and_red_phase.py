"""Independent frozen tests for v0.4 Wave 1: frozen dependencies and PLAN RED-phase check."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import yaml

from custos.cli import EXIT_FAIL, EXIT_OK, main

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _run_cli(
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> tuple[int, dict[str, Any]]:
    code = main(argv)
    out = capsys.readouterr().out.strip()
    return code, json.loads(out)


def _init_repo(tmp_path: Path, *, change: str = "demo-v04") -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        f"""
[tool.custos]
runner = "pytest"
runner_python = {sys.executable!r}
openspec = true
default_tier = "R2"

[tool.custos.risk_floor]
"src/**" = "R2"
"tests/**" = "R2"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (repo / "openspec" / "changes" / change).mkdir(parents=True)
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b - 1\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test_base.py").write_text(
        "def test_base() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def test_frozen_fixture_in_conftest_modified_fails_verify(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "conftest.py").write_text(
        "import pytest\n\n"
        "@pytest.fixture\n"
        "def reference_value() -> int:\n"
        "    return 5\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_precision.py").write_text(
        "def test_precision(reference_value: int) -> None:\n    assert reference_value == 5\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan with conftest fixture")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, plan_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--freeze-dependencies",
        ],
    )
    assert code == EXIT_OK, plan_payload
    acc_path = repo / "openspec" / "changes" / "demo-v04" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert "tests/conftest.py" in acc_doc["frozen_dependencies"]
    assert "reference_value" in acc_doc["frozen_dependencies"]["tests/conftest.py"]

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Modify the conftest fixture without touching test_precision body -> MUST FAIL.
    (repo / "tests" / "conftest.py").write_text(
        "import pytest\n\n"
        "@pytest.fixture\n"
        "def reference_value() -> int:\n"
        "    return 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/conftest.py")
    _git(repo, "commit", "-m", "alter conftest fixture")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in verify_payload["errors"]}
    assert "plan.frozen_dependency_modified" in codes


def test_frozen_local_helper_modified_fails_verify(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_helper.py").write_text(
        "def _expected_score() -> int:\n"
        "    return 100\n\n"
        "def test_score() -> None:\n"
        "    assert _expected_score() == 100\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_helper.py")
    _git(repo, "commit", "-m", "plan with local helper")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--freeze-dependencies",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Alter helper while leaving test_score body untouched.
    (repo / "tests" / "test_helper.py").write_text(
        "def _expected_score() -> int:\n"
        "    return 100 + 0\n\n"
        "def test_score() -> None:\n"
        "    assert _expected_score() == 100\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_helper.py")
    _git(repo, "commit", "-m", "modify local helper")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in verify_payload["errors"]}
    assert "plan.frozen_dependency_modified" in codes


def test_adding_unused_helper_after_plan_succeeds(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_helper.py").write_text(
        "def _expected_score() -> int:\n"
        "    return 100\n\n"
        "def test_score() -> None:\n"
        "    assert _expected_score() == 100\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_helper.py")
    _git(repo, "commit", "-m", "plan")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--freeze-dependencies",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Add a brand new unrelated helper and test -> append-only MUST PASS.
    (repo / "tests" / "test_helper.py").write_text(
        "def _expected_score() -> int:\n"
        "    return 100\n\n"
        "def _new_helper() -> int:\n"
        "    return 200\n\n"
        "def test_score() -> None:\n"
        "    assert _expected_score() == 100\n\n"
        "def test_extra() -> None:\n"
        "    assert _new_helper() == 200\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_helper.py")
    _git(repo, "commit", "-m", "add extra helper and test")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_OK, verify_payload


def test_verify_red_bugfix_passes_when_frozen_test_fails_on_base(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_bugfix.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))\n"
        "from calc import add\n\n"
        "def test_add_bugfix() -> None:\n"
        "    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_bugfix.py")
    _git(repo, "commit", "-m", "add failing bugfix test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--verify-red",
            "--change-type",
            "bugfix",
        ],
    )
    assert code == EXIT_OK, payload
    acc_path = repo / "openspec" / "changes" / "demo-v04" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert acc_doc["red_phase"]["change_type"] == "bugfix"
    assert acc_doc["red_phase"]["results"]["tests/test_bugfix.py::test_add_bugfix"] == "RED"


def test_verify_red_bugfix_fails_when_frozen_test_already_green_on_base(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_already_green.py").write_text(
        "def test_trivial() -> None:\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_already_green.py")
    _git(repo, "commit", "-m", "add already green test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--verify-red",
            "--change-type",
            "bugfix",
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in payload["errors"]}
    assert "plan.red_phase_not_red" in codes


def test_verify_red_refactor_allows_green_on_base(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_refactor.py").write_text(
        "def test_preserved_behavior() -> None:\n    assert 2 * 2 == 4\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_refactor.py")
    _git(repo, "commit", "-m", "add regression test for refactor")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--verify-red",
            "--change-type",
            "refactor",
        ],
    )
    assert code == EXIT_OK, payload
    acc_path = repo / "openspec" / "changes" / "demo-v04" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert acc_doc["red_phase"]["results"]["tests/test_refactor.py::test_preserved_behavior"] == (
        "GREEN"
    )


def test_verify_red_skipped_test_fails_as_invalid(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_skipped.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.skip(reason='not ready')\n"
        "def test_skipped_case() -> None:\n"
        "    assert False\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_skipped.py")
    _git(repo, "commit", "-m", "add skipped test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v04",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--verify-red",
            "--change-type",
            "bugfix",
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in payload["errors"]}
    assert "plan.red_phase_invalid" in codes
