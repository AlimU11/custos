"""Independent frozen tests for v0.4 Wave 3: dual-run independent expectations."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import yaml

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main
from custos.skills import run_skills_sync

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


def _init_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        "[tool.custos]\nopenspec = false\ndefault_tier = 'R1'\n",
        encoding="utf-8",
    )
    run_skills_sync(repo)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "head")
    return repo, base_sha


def _self_cli_cmd() -> str:
    return f'"{sys.executable}" -m custos.cli'


def test_dual_run_scenarios_file_passes_when_expectations_met(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Scenarios file with matching exit_code and error_codes passes and writes receipt."""
    repo, base_sha = _init_repo(tmp_path)
    scenarios_file = tmp_path / "scenarios.yaml"
    scenarios_file.write_text(
        yaml.safe_dump(
            {
                "scenarios": [
                    {
                        "id": "doctor_clean",
                        "command": "doctor",
                        "expected": {"exit_code": 0, "error_codes": []},
                    },
                    {
                        "id": "reject_invalid_ref",
                        "command": "tier --base NONEXISTENT_REF",
                        "expected": {
                            "exit_code": 2,
                            "error_codes": ["git.invalid_revision"],
                        },
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    receipt_path = tmp_path / "dual_run.json"
    cmd_str = _self_cli_cmd()

    rc, out = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(scenarios_file),
            "--write-receipt",
            str(receipt_path),
        ],
    )
    assert rc == EXIT_OK
    assert out["status"] == "pass"
    scenarios = out["data"]["scenarios"]
    assert [s["id"] for s in scenarios] == ["doctor_clean", "reject_invalid_ref"]
    assert all(s["expectation_met"] is True for s in scenarios)

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["kind"] == "dual_run"
    assert receipt["status"] == "pass"


def test_dual_run_scenarios_file_fails_when_both_clis_fail_identically(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Identical trusted/candidate failures violating expected.exit_code fail dual-run."""
    repo, base_sha = _init_repo(tmp_path)
    scenarios_file = tmp_path / "scenarios.yaml"
    scenarios_file.write_text(
        yaml.safe_dump(
            {
                "scenarios": [
                    {
                        "id": "both_broken",
                        "command": "tier --base NONEXISTENT_REF",
                        "expected": {"exit_code": 0},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    cmd_str = _self_cli_cmd()

    rc, out = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(scenarios_file),
            "--allow-diff",
            "both_broken:must not bypass oracle",
        ],
    )
    assert rc == EXIT_FAIL
    assert out["status"] == "fail"
    assert out["data"]["scenarios"][0]["match"] is True
    assert out["data"]["scenarios"][0]["expectation_met"] is False
    codes = {e["code"] for e in out["errors"]}
    assert "dual_run.expectation_failed" in codes


def test_dual_run_scenarios_file_fails_on_missing_expected_error_code(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Candidate missing a declared expected.error_codes entry fails with expectation_failed."""
    repo, base_sha = _init_repo(tmp_path)
    scenarios_file = tmp_path / "scenarios.yaml"
    scenarios_file.write_text(
        yaml.safe_dump(
            {
                "scenarios": [
                    {
                        "id": "wrong_error_code",
                        "command": "tier --base NONEXISTENT_REF",
                        "expected": {
                            "exit_code": 2,
                            "error_codes": ["some.other_code"],
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    cmd_str = _self_cli_cmd()

    rc, out = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(scenarios_file),
        ],
    )
    assert rc == EXIT_FAIL
    codes = {e["code"] for e in out["errors"]}
    assert "dual_run.expectation_failed" in codes


def test_dual_run_invalid_or_missing_scenarios_file_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing or malformed --scenarios-file exits with code 2 and invalid_scenarios_file."""
    repo, base_sha = _init_repo(tmp_path)
    cmd_str = _self_cli_cmd()

    rc_missing, out_missing = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(tmp_path / "does_not_exist.yaml"),
        ],
    )
    assert rc_missing == EXIT_ERROR
    assert {e["code"] for e in out_missing["errors"]} == {"dual_run.invalid_scenarios_file"}

    bad_file = tmp_path / "bad.yaml"
    bad_file.write_text("scenarios: not-a-list\n", encoding="utf-8")
    rc_bad, out_bad = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(bad_file),
        ],
    )
    assert rc_bad == EXIT_ERROR
    assert {e["code"] for e in out_bad["errors"]} == {"dual_run.invalid_scenarios_file"}

    no_cmd = tmp_path / "no_cmd.yaml"
    no_cmd.write_text(yaml.safe_dump({"scenarios": [{"id": "x"}]}), encoding="utf-8")
    rc_no_cmd, out_no_cmd = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            cmd_str,
            "--candidate-cmd",
            cmd_str,
            "--scenarios-file",
            str(no_cmd),
        ],
    )
    assert rc_no_cmd == EXIT_ERROR
    assert {e["code"] for e in out_no_cmd["errors"]} == {"dual_run.invalid_scenarios_file"}
