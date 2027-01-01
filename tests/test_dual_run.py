"""Independent frozen tests for Wave 1: resilient provenance, gate facade, and custos dual-run."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import custos.gate as gate_mod
from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main
from custos.config import load_config
from custos.gate import run_accept, run_doctor, run_plan, run_verify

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


def _init_r4_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    """Create a clean temporary Git repo with BASE -> PLAN -> HEAD at tier R4."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        """
[tool.custos]
runner = "unittest"
openspec = true
default_tier = "R2"
stand_commands = [["{python}", "-c", "print('stand ok')"]]

[tool.custos.risk_floor]
"src/core.py" = "R4"
"tests/**" = "R2"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (repo / "openspec").mkdir()
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (repo / "openspec" / "changes" / "demo-r4").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "core.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "test_base.py").write_text(
        "import unittest\n\n"
        "class BaseTest(unittest.TestCase):\n"
        "    def test_base(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_frozen.py").write_text(
        "import unittest\n\n"
        "class FrozenTest(unittest.TestCase):\n"
        "    def test_contract(self):\n"
        "        self.assertEqual(2, 2)\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_frozen.py")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo, cfg, change="demo-r4", base=base_sha, head=plan_sha, declared_tier="R4"
    )
    assert plan_res.exit_code == EXIT_OK

    (repo / "src" / "core.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "head")
    head_sha = _git(repo, "rev-parse", "HEAD")
    return repo, base_sha, plan_sha, head_sha


def _write_mock_cli(path: Path, *, version: str, payload: dict[str, Any], exit_code: int) -> str:
    """Create a small Python script simulating a custos CLI binary."""
    script = f"""
import json, sys
if "--version" in sys.argv:
    print("custos {version}")
    raise SystemExit(0)
print(json.dumps({payload!r}))
raise SystemExit({exit_code})
""".lstrip()
    path.write_text(script, encoding="utf-8")
    return f'"{sys.executable}" "{path}"'


def test_gate_public_api_exports() -> None:
    expected = (
        "run_doctor",
        "run_tier",
        "run_plan",
        "run_verify",
        "run_accept",
        "run_archive_check",
        "run_dual_run",
    )
    for name in expected:
        assert hasattr(gate_mod, name), f"custos.gate missing public export {name}"
        assert callable(getattr(gate_mod, name))


def test_doctor_preserves_git_sha_when_git_status_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _base, _plan, _head = _init_r4_repo(tmp_path)
    real_run = subprocess.run

    def fake_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if isinstance(cmd, list) and cmd and cmd[0] == "git":
            if "rev-parse" in cmd and "--short=12" in cmd:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="abcdef123456\n", stderr=""
                )
            if "status" in cmd and "--porcelain" in cmd:
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=128,
                    stdout="",
                    stderr="fatal: this operation must be run in a work tree\n",
                )
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = run_doctor(repo, load_config(repo))
    custos_info = res.data["custos"]
    assert custos_info["editable"] is True
    assert custos_info["git_sha"] == "abcdef123456"
    assert custos_info["dirty"] is None


def test_dual_run_matching_outcomes_and_r4_accept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base_sha, plan_sha, head_sha = _init_r4_repo(tmp_path)
    cfg = load_config(repo)

    ok_payload = {
        "command": "verify",
        "status": "pass",
        "exit_code": 0,
        "data": {"effective_tier": "R4"},
        "errors": [],
    }
    trusted_cmd = _write_mock_cli(
        tmp_path / "trusted_cli.py", version="0.2.2", payload=ok_payload, exit_code=0
    )
    candidate_cmd = _write_mock_cli(
        tmp_path / "candidate_cli.py", version="0.3.0", payload=ok_payload, exit_code=0
    )

    receipt_dir = tmp_path / "receipts"
    dual_receipt = receipt_dir / "dual_run.json"
    code = main(
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--head",
            head_sha,
            "--trusted-cmd",
            trusted_cmd,
            "--candidate-cmd",
            candidate_cmd,
            "--scenario",
            f"verify demo-r4 --base {base_sha} --head {head_sha}",
            "--write-receipt",
            str(dual_receipt),
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == EXIT_OK
    assert out["status"] == "pass"
    assert out["data"]["trusted_version"] == "0.2.2"
    assert out["data"]["candidate_version"] == "0.3.0"
    assert len(out["data"]["scenarios"]) == 1
    assert out["data"]["scenarios"][0]["match"] is True
    assert dual_receipt.is_file()

    rcpt_doc = json.loads(dual_receipt.read_text(encoding="utf-8"))
    assert rcpt_doc["kind"] == "dual_run"
    assert rcpt_doc["base_sha"] == base_sha
    assert rcpt_doc["head_sha"] == head_sha
    assert rcpt_doc["status"] == "pass"
    assert rcpt_doc["exit_code"] == EXIT_OK

    # Wire the emitted dual_run receipt into R4 custos accept.
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps({"base_sha": base_sha, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    verify_receipt = receipt_dir / "verify_all.json"
    verify_res = run_verify(
        repo,
        cfg,
        change="demo-r4",
        base=base_sha,
        head=head_sha,
        frozen=plan_sha,
        stage="all",
        review_path=str(review_path),
        write_receipt=str(verify_receipt),
    )
    assert verify_res.exit_code == EXIT_OK

    mutate_receipt = receipt_dir / "mutate.json"
    mutate_receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "mutate",
                "base_sha": base_sha,
                "head_sha": head_sha,
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )

    accept_res = run_accept(
        repo,
        cfg,
        change="demo-r4",
        base=base_sha,
        head=head_sha,
        frozen=plan_sha,
        review_path=str(review_path),
        receipt_dir=str(receipt_dir),
    )
    assert accept_res.exit_code == EXIT_OK
    assert accept_res.data["accepted"] is True
    assert accept_res.data["missing_obligations"] == []
    assert "dual_run" in accept_res.data["satisfied_obligations"]


def test_dual_run_unexpected_diff_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base_sha, _plan_sha, head_sha = _init_r4_repo(tmp_path)
    trusted_cmd = _write_mock_cli(
        tmp_path / "trusted_cli.py",
        version="0.2.0",
        payload={"command": "verify", "status": "pass", "exit_code": 0, "data": {}, "errors": []},
        exit_code=0,
    )
    candidate_cmd = _write_mock_cli(
        tmp_path / "candidate_cli.py",
        version="0.2.2",
        payload={
            "command": "verify",
            "status": "fail",
            "exit_code": 1,
            "data": {},
            "errors": [{"code": "tests.frozen_not_executed", "message": "not collected"}],
        },
        exit_code=1,
    )
    receipt_path = tmp_path / "dual_fail.json"
    code = main(
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--head",
            head_sha,
            "--trusted-cmd",
            trusted_cmd,
            "--candidate-cmd",
            candidate_cmd,
            "--scenario",
            "verify --base BASE",
            "--write-receipt",
            str(receipt_path),
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == EXIT_FAIL
    assert out["status"] == "fail"
    assert any(err["code"] == "dual_run.unexpected_diff" for err in out["errors"])
    assert out["data"]["scenarios"][0]["match"] is False
    rcpt_doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert rcpt_doc["status"] == "fail"
    assert rcpt_doc["exit_code"] == EXIT_FAIL


def test_dual_run_justified_allow_diff_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base_sha, _plan_sha, head_sha = _init_r4_repo(tmp_path)
    trusted_cmd = _write_mock_cli(
        tmp_path / "trusted_cli.py",
        version="0.2.0",
        payload={"command": "verify", "status": "pass", "exit_code": 0, "data": {}, "errors": []},
        exit_code=0,
    )
    candidate_cmd = _write_mock_cli(
        tmp_path / "candidate_cli.py",
        version="0.2.2",
        payload={
            "command": "verify",
            "status": "fail",
            "exit_code": 1,
            "data": {},
            "errors": [{"code": "tests.frozen_not_executed", "message": "not collected"}],
        },
        exit_code=1,
    )
    receipt_path = tmp_path / "dual_justified.json"
    code = main(
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--head",
            head_sha,
            "--trusted-cmd",
            trusted_cmd,
            "--candidate-cmd",
            candidate_cmd,
            "--scenario",
            "verify --base BASE",
            "--allow-diff",
            "tests.frozen_not_executed:fixed P1 ambiguity",
            "--write-receipt",
            str(receipt_path),
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == EXIT_OK
    assert out["status"] == "pass"
    assert out["data"]["scenarios"][0]["allowed_diff_reason"] == "fixed P1 ambiguity"
    rcpt_doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert rcpt_doc["kind"] == "dual_run"
    assert rcpt_doc["status"] == "pass"
    assert rcpt_doc["exit_code"] == EXIT_OK


def test_dual_run_rejects_dirty_checkout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, base_sha, _plan_sha, head_sha = _init_r4_repo(tmp_path)
    (repo / "src" / "core.py").write_text("VALUE = 999\n", encoding="utf-8")
    code = main(
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--head",
            head_sha,
            "--trusted-cmd",
            f'"{sys.executable}" -m custos',
            "--candidate-cmd",
            f'"{sys.executable}" -m custos',
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == EXIT_ERROR
    assert any(err["code"] == "git.dirty_checkout" for err in out["errors"])
