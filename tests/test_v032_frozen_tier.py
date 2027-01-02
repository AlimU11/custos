"""Independent frozen tests for v0.3.2 fixes: Q08 (frozen tier floor) and Q09 (git cat-file)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import yaml

from custos import _git as git_mod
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


def _init_repo(
    tmp_path: Path,
    *,
    change: str = "demo-v032",
    default_tier: str = "R2",
    floor_block: str = '"src/**" = "R2"\n"tests/**" = "R2"',
) -> Path:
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
default_tier = "{default_tier}"

[tool.custos.risk_floor]
{floor_block}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (repo / "openspec" / "changes" / change).mkdir(parents=True)
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_base.py").write_text(
        "def test_base() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def test_q08_cli_tier_downgrade_below_frozen_plan_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_contract.py").write_text(
        "def test_contract() -> None:\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_contract.py")
    _git(repo, "commit", "-m", "plan tests")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v032",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--tier",
            "R3",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze R3 plan")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "implement")

    # Attempting to downgrade frozen R3 plan to R2 via --tier R2 MUST fail in verify & accept.
    code, v_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v032",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
            "--tier",
            "R2",
        ],
    )
    assert code == EXIT_FAIL
    assert "risk.frozen_tier_downgrade" in {e.get("code") for e in v_payload["errors"]}

    code, a_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v032",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
            "--tier",
            "R2",
        ],
    )
    assert code == EXIT_FAIL
    assert a_payload["data"]["accepted"] is False
    assert "risk.frozen_tier_downgrade" in {e.get("code") for e in a_payload["errors"]}


def test_q08_working_tree_acceptance_downgrade_r2_to_r1_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(
        tmp_path,
        default_tier="R1",
        floor_block='"src/**" = "R1"\n"tests/**" = "R1"',
    )
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_contract.py").write_text(
        "def test_contract() -> None:\n    assert 2 == 2\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_contract.py")
    _git(repo, "commit", "-m", "plan tests")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v032",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--tier",
            "R2",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze R2 plan")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Tamper acceptance.yaml after PLAN by lowering risk_tier from R2 to R1.
    acc_path = repo / "openspec" / "changes" / "demo-v032" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["risk_tier"] = "R1"
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "downgrade acceptance risk_tier to R1")

    code, v_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v032",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    assert "risk.frozen_tier_downgrade" in {e.get("code") for e in v_payload["errors"]}

    code, a_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v032",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    assert a_payload["data"]["accepted"] is False
    assert "risk.frozen_tier_downgrade" in {e.get("code") for e in a_payload["errors"]}


def test_q08_accept_rejects_lower_tier_verify_receipt(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_contract.py").write_text(
        "def test_contract() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_contract.py")
    _git(repo, "commit", "-m", "plan tests")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v032",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--tier",
            "R3",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze R3 plan")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")
    head_sha = frozen_plan_sha

    r2_receipt = tmp_path / "verify_r2.json"
    r2_receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "stage": "local",
                "base_sha": base_sha,
                "head_sha": head_sha,
                "effective_tier": "R2",
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )

    code, a_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v032",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
            "--receipt",
            str(r2_receipt),
        ],
    )
    assert code == EXIT_FAIL
    assert a_payload["data"]["accepted"] is False
    assert "accept.receipt_tier_insufficient" in {e.get("code") for e in a_payload["errors"]}


def test_q09_show_file_at_rev_uses_cat_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _init_repo(tmp_path)
    head_sha = _git(repo, "rev-parse", "HEAD")

    recorded_args: list[tuple[str, ...]] = []
    real_run_git = git_mod.run_git

    def _spy_run_git(repo_root: Path, *args: str) -> str:
        recorded_args.append(args)
        return real_run_git(repo_root, *args)

    monkeypatch.setattr(git_mod, "run_git", _spy_run_git)
    content = git_mod.show_file_at_rev(repo, head_sha, "src/app.py")
    assert "VALUE = 1" in content
    assert recorded_args == [("cat-file", "-p", f"{head_sha}:src/app.py")]
