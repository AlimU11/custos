"""Independent frozen tests for v0.3.1 qualification fixes (Q01-Q07)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import yaml

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK, main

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


def _init_pytest_repo(tmp_path: Path, *, change: str = "demo-v031") -> Path:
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
    (repo / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_base.py").write_text(
        "def test_base() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def test_q01_q02_tampered_frozen_instances_and_matrix_after_plan_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    delta_spec = repo / "openspec" / "changes" / "demo-v031" / "specs" / "metrics" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "## ADDED Requirements\n\n"
        "### Requirement: Row Count\n"
        "Count rows across backends.\n\n"
        "#### Scenario: Empty dataset\n"
        "- **WHEN** dataset is empty\n"
        "- **THEN** count is zero\n",
        encoding="utf-8",
    )
    (repo / "src" / "backends.py").write_text("BACKENDS = ['pg', 'ch']\n", encoding="utf-8")
    (repo / "tests" / "conftest.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))\n"
        "from backends import BACKENDS\n\n"
        "def pytest_generate_tests(metafunc):\n"
        "    if 'backend' in metafunc.fixturenames:\n"
        "        metafunc.parametrize('backend', BACKENDS)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_matrix.py").write_text(
        "def test_empty(backend: str) -> None:\n    assert bool(backend)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations commit P")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v031",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--freeze-instances",
        ],
    )
    assert code == EXIT_OK

    acc_path = repo / "openspec" / "changes" / "demo-v031" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["dimensions"] = {"backend": ["pg", "ch", "duckdb"]}
    acc_doc["requirements"] = {
        "MET-001": {
            "spec": "openspec/changes/demo-v031/specs/metrics/spec.md",
            "scenarios": {
                "MET-101": {
                    "title": "Empty dataset",
                    "applies_to": {"backend": ["pg", "ch"]},
                    "excluded": [
                        {
                            "coords": {"backend": "duckdb"},
                            "status": "unsupported",
                            "reason": "planned later",
                        }
                    ],
                    "checks": [
                        {
                            "kind": "pytest",
                            "nodeid": "tests/test_matrix.py::test_empty[{backend}]",
                        }
                    ],
                }
            },
        }
    }
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze acceptance.yaml at PLAN commit A")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Clean verify referencing frozen_plan_sha (commit A containing acceptance.yaml) MUST pass.
    code, ok_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_OK, ok_payload

    # Tamper after PLAN: drop ch from backends, remove ch from frozen_instances, move ch to excluded
    (repo / "src" / "backends.py").write_text("BACKENDS = ['pg']\n", encoding="utf-8")
    acc_doc["frozen_instances"] = ["tests/test_matrix.py::test_empty[pg]"]
    acc_doc["requirements"]["MET-001"]["scenarios"]["MET-101"]["applies_to"] = {"backend": ["pg"]}
    acc_doc["requirements"]["MET-001"]["scenarios"]["MET-101"]["excluded"].append(
        {"coords": {"backend": "ch"}, "status": "unsupported", "reason": "dropped after plan"}
    )
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "tamper acceptance.yaml and drop ch")

    code, fail_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in fail_payload["errors"]}
    assert "plan.acceptance_tampered" in codes
    assert "tests.frozen_instance_not_executed" in codes
    assert "obligation.unsatisfied" in codes


def test_q03_empty_applies_to_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    delta_spec = repo / "openspec" / "changes" / "demo-v031" / "specs" / "metrics" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "## ADDED Requirements\n\n"
        "### Requirement: Row Count\n"
        "Count rows.\n\n"
        "#### Scenario: Empty dataset\n"
        "- **WHEN** empty\n"
        "- **THEN** zero\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_one.py").write_text(
        "def test_one() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v031", "--base", base_sha, "--head", exp_sha],
    )
    assert code == EXIT_OK

    acc_path = repo / "openspec" / "changes" / "demo-v031" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["schema_version"] = 2
    acc_doc["dimensions"] = {"backend": ["pg", "ch"]}
    acc_doc["requirements"] = {
        "MET-001": {
            "spec": "openspec/changes/demo-v031/specs/metrics/spec.md",
            "scenarios": {
                "MET-101": {
                    "title": "Empty dataset",
                    "applies_to": {"backend": []},
                    "checks": [{"kind": "pytest", "nodeid": "tests/test_one.py::test_one"}],
                }
            },
        }
    }
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit empty applies_to")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in payload["errors"]]
    assert "matrix.empty_applies_to" in codes


def test_q04_static_parametrize_append_only_extension_passes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_static.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('db', ['pg', 'ch'])\n"
        "def test_adapter(db: str) -> None:\n"
        "    assert db in ('pg', 'ch', 'duck')\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_static.py")
    _git(repo, "commit", "-m", "plan static parametrize")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v031",
            "--base",
            base_sha,
            "--head",
            exp_sha,
            "--freeze-instances",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    # Appending 'duck' to static @pytest.mark.parametrize preserves prior values & body -> PASS.
    (repo / "tests" / "test_static.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('db', ['pg', 'ch', 'duck'])\n"
        "def test_adapter(db: str) -> None:\n"
        "    assert db in ('pg', 'ch', 'duck')\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_static.py")
    _git(repo, "commit", "-m", "append duck parameter")

    code, ok_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_OK, ok_payload

    # Mutating an existing literal value ('ch' -> 'sqlite') MUST still fail.
    (repo / "tests" / "test_static.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('db', ['pg', 'sqlite', 'duck'])\n"
        "def test_adapter(db: str) -> None:\n"
        "    assert db in ('pg', 'ch', 'duck')\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_static.py")
    _git(repo, "commit", "-m", "replace ch with sqlite")

    code, fail_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = {err.get("code") for err in fail_payload["errors"]}
    assert "plan.frozen_test_modified" in codes


def test_q05_pytest_invocation_error_classifies_as_env_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    delta_spec = repo / "openspec" / "changes" / "demo-v031" / "specs" / "metrics" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "## ADDED Requirements\n\n"
        "### Requirement: Row Count\n"
        "Count rows.\n\n"
        "#### Scenario: Empty dataset\n"
        "- **WHEN** empty\n"
        "- **THEN** zero\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_one.py").write_text(
        "def test_one() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    exp_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v031", "--base", base_sha, "--head", exp_sha],
    )
    assert code == EXIT_OK

    acc_path = repo / "openspec" / "changes" / "demo-v031" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["schema_version"] = 2
    acc_doc["requirements"] = {
        "MET-001": {
            "spec": "openspec/changes/demo-v031/specs/metrics/spec.md",
            "scenarios": {
                "MET-101": {
                    "title": "Empty dataset",
                    "checks": [{"kind": "pytest", "nodeid": "tests/test_one.py::test_one"}],
                }
            },
        }
    }
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit v2 acceptance")
    frozen_plan_sha = _git(repo, "rev-parse", "HEAD")

    monkeypatch.setenv("PYTEST_ADDOPTS", "--nonexistent-custos-flag-xyz")
    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v031",
            "--base",
            base_sha,
            "--frozen",
            frozen_plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    obligations = payload["data"]["matrix"]["obligations"]
    assert obligations
    assert obligations[0]["state"] == "ENV_ERROR"


def test_q06_dual_run_allow_diff_by_scenario_id(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    trusted = tmp_path / "trusted.py"
    trusted.write_text(
        "import json, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('custos 0.2.2')\n"
        "    raise SystemExit(0)\n"
        "print(json.dumps({'errors': []}))\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    candidate = tmp_path / "candidate.py"
    candidate.write_text(
        "import json, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('custos 0.3.1')\n"
        "    raise SystemExit(0)\n"
        "print(json.dumps({'errors': [{'code': 'x.y'}]}))\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "dual-run",
            "--base",
            base_sha,
            "--trusted-cmd",
            f'"{sys.executable}" "{trusted}"',
            "--candidate-cmd",
            f'"{sys.executable}" "{candidate}"',
            "--scenario",
            "doctor",
            "--allow-diff",
            "scenario-0:expected behavioral improvement",
        ],
    )
    assert code == EXIT_OK, payload
    assert payload["data"]["scenarios"][0]["id"] == "scenario-0"
    assert payload["data"]["scenarios"][0]["allowed_diff_reason"] == (
        "expected behavioral improvement"
    )


def test_q07_profile_invalid_obligation_and_minimum_tier(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "bad_obs.yaml").write_text(
        yaml.safe_dump(
            {"profile": "bad_obs", "extends": "pure", "obligations": ["precision"]},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (profiles_dir / "strict_metric.yaml").write_text(
        yaml.safe_dump(
            {
                "profile": "strict_metric",
                "extends": "pure",
                "default_tier": "R3",
                "minimum_tier": "R3",
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (repo / "tests" / "test_ok.py").write_text(
        "def test_ok() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add profiles and test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    # 1. Bare string in obligations -> structured profile.invalid_obligation (exit 2).
    code, bad_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v031",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--profile",
            "bad_obs",
        ],
    )
    assert code == EXIT_ERROR
    codes = [err.get("code") for err in bad_payload["errors"]]
    assert "profile.invalid_obligation" in codes

    # 2. CLI --tier R2 below profile minimum_tier R3 -> profile.downgrade_forbidden (exit 1).
    code, min_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v031",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--profile",
            "strict_metric",
            "--tier",
            "R2",
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in min_payload["errors"]]
    assert "profile.downgrade_forbidden" in codes
