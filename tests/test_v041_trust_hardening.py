"""Regression tests for v0.4.1 trust hardening (Q10, Q11, Q12, Q13)."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import yaml

from custos.config import load_config
from custos.gate import run_accept, run_plan, run_verify

if TYPE_CHECKING:
    from pathlib import Path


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
        '"src/**" = "R2"\n',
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


def test_q10_nested_conftest_rebound_fails_verify_and_accept(tmp_path: Path) -> None:
    """Shadowing a frozen conftest fixture in a nested conftest.py must fail verify and accept."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "q10-rebind")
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
        change="q10-rebind",
        base=base_sha,
        freeze_dependencies=True,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    # Break implementation AND add a nearer nested conftest.py that shadows `reference`.
    (repo / "src" / "calc.py").write_text("def count() -> int:\n    return 0\n", encoding="utf-8")
    (repo / "tests" / "unit" / "conftest.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef reference():\n    return 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "shadow fixture")

    receipt = str(tmp_path / "verify_q10.json")
    ver = run_verify(
        repo,
        cfg,
        change="q10-rebind",
        base=base_sha,
        frozen=plan_sha,
        runner_python=sys.executable,
        write_receipt=receipt,
    )
    assert ver.exit_code == 1
    assert any(e["code"] == "plan.frozen_dependency_rebound" for e in ver.errors), ver.errors

    acc = run_accept(
        repo,
        cfg,
        change="q10-rebind",
        base=base_sha,
        frozen=plan_sha,
        receipt_paths=[receipt],
    )
    assert acc.exit_code == 1
    assert acc.data["accepted"] is False
    assert any(e["code"] == "plan.frozen_dependency_rebound" for e in acc.errors), acc.errors


def test_q10_unrelated_nested_conftest_passes(tmp_path: Path) -> None:
    """Adding a nested conftest.py with an unrelated fixture must not trigger rebinding failure."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "q10-ok")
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
        change="q10-ok",
        base=base_sha,
        freeze_dependencies=True,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "unit" / "conftest.py").write_text(
        "import pytest\n\n@pytest.fixture\ndef unrelated_fixture():\n    return 99\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "unrelated nested conftest")

    ver = run_verify(
        repo,
        cfg,
        change="q10-ok",
        base=base_sha,
        frozen=plan_sha,
        runner_python=sys.executable,
    )
    assert ver.exit_code == 0, ver.errors


def test_q11_missing_fixture_on_red_phase_is_invalid(tmp_path: Path) -> None:
    """A test failing pytest setup due to a missing fixture must be INVALID, not RED."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "q11-red")
    (repo / "tests" / "test_broken_setup.py").write_text(
        "def test_case(nonexistent_fixture):\n    assert nonexistent_fixture == 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "broken test setup")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="q11-red",
        base=base_sha,
        verify_red=True,
        change_type="bugfix",
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 1
    assert any(e["code"] == "plan.red_phase_invalid" for e in plan_res.errors), plan_res.errors
    red_results = plan_res.data.get("red_phase", {}).get("results", {})
    assert red_results.get("tests/test_broken_setup.py::test_case") == "INVALID", red_results


def test_q12_attestation_key_stripped_from_pytest_subprocess(tmp_path: Path, monkeypatch) -> None:
    """Candidate pytest subprocesses must not inherit the attestation signing key env var."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "q12-env")
    (repo / "tests" / "test_env_isolation.py").write_text(
        "import os\n\n"
        "def test_no_signing_keys_in_env():\n"
        '    assert "CUSTOS_ATTESTATION_KEY" not in os.environ\n'
        '    assert "CUSTOM_SIGN_KEY" not in os.environ\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "env isolation test")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="q12-env",
        base=base_sha,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "ephemeral-test-secret-default")
    monkeypatch.setenv("CUSTOM_SIGN_KEY", "ephemeral-test-secret-custom")

    receipt = str(tmp_path / "verify_q12.json")
    ver = run_verify(
        repo,
        cfg,
        change="q12-env",
        base=base_sha,
        frozen=plan_sha,
        runner_python=sys.executable,
        write_receipt=receipt,
        attestation_key_env="CUSTOM_SIGN_KEY",
    )
    assert ver.exit_code == 0, ver.errors

    acc = run_accept(
        repo,
        cfg,
        change="q12-env",
        base=base_sha,
        frozen=plan_sha,
        receipt_paths=[receipt],
        require_attestation=True,
        attestation_key_env="CUSTOM_SIGN_KEY",
    )
    assert acc.exit_code == 0, acc.errors
    assert acc.data["accepted"] is True


def test_q13_unknown_profile_evidence_rejected_at_plan(tmp_path: Path) -> None:
    """A custom profile declaring an unknown obligation evidence kind must fail custos plan."""
    repo, base_sha = _init_repo(
        tmp_path, extra_pyproject='profiles_dir = ".custos/profiles"\n'
    )
    _prepare_change(repo, "q13-plan")
    prof_dir = repo / ".custos" / "profiles"
    prof_dir.mkdir(parents=True)
    (prof_dir / "typo.yaml").write_text(
        "profile: typo\n"
        "extends: pure\n"
        "obligations:\n"
        "  - id: db_contract\n"
        "    evidence: matrx\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_feature.py").write_text(
        "def test_feature():\n    assert 1 == 1\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add typo profile")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="q13-plan",
        base=base_sha,
        profile="typo",
        runner_python=sys.executable,
    )
    assert plan_res.exit_code != 0
    assert any(e["code"] == "profile.invalid_evidence" for e in plan_res.errors), plan_res.errors


def test_q13_unknown_profile_evidence_rejected_at_verify_and_accept(tmp_path: Path) -> None:
    """Unknown or empty obligation evidence in PLAN acceptance.yaml must fail verify and accept."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "q13-accept")
    (repo / "tests" / "test_feature.py").write_text(
        "def test_feature():\n    assert 1 == 1\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo,
        cfg,
        change="q13-accept",
        base=base_sha,
        runner_python=sys.executable,
    )
    assert plan_res.exit_code == 0, plan_res.errors

    acc_path = repo / "openspec" / "changes" / "q13-accept" / "acceptance.yaml"
    doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    doc["obligations"] = [{"id": "db_contract", "evidence": "matrx"}]
    acc_path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan with invalid evidence")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    receipt = str(tmp_path / "verify_q13.json")
    ver = run_verify(
        repo,
        cfg,
        change="q13-accept",
        base=base_sha,
        frozen=plan_sha,
        runner_python=sys.executable,
        write_receipt=receipt,
    )
    assert ver.exit_code == 1
    assert any(e["code"] == "profile.invalid_evidence" for e in ver.errors), ver.errors

    acc = run_accept(
        repo,
        cfg,
        change="q13-accept",
        base=base_sha,
        frozen=plan_sha,
        receipt_paths=[receipt],
    )
    assert acc.exit_code == 1
    assert acc.data["accepted"] is False
    assert any(e["code"] == "profile.invalid_evidence" for e in acc.errors), acc.errors
