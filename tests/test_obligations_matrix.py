"""Independent frozen tests for Wave 2: obligations, traceability, instances, and receipts."""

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


def _init_pytest_repo(
    tmp_path: Path,
    *,
    change: str = "demo-v2",
    extra_config: str = "",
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
default_tier = "R2"
{extra_config}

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


def test_deselected_parameterized_instance_fails_verify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_matrix.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('db', ['pg', 'ch'])\n"
        "def test_adapter(db: str) -> None:\n"
        "    assert db in ('pg', 'ch')\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_matrix.py")
    _git(repo, "commit", "-m", "plan tests")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, plan_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v2",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--freeze-instances",
        ],
    )
    assert code == EXIT_OK
    assert plan_payload["data"]["schema_version"] == 2
    acc_path = repo / "openspec" / "changes" / "demo-v2" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert "tests/test_matrix.py::test_adapter[pg]" in acc_doc["frozen_instances"]
    assert "tests/test_matrix.py::test_adapter[ch]" in acc_doc["frozen_instances"]

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")

    (repo / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "implement")

    monkeypatch.setenv("PYTEST_ADDOPTS", "-k 'not test_adapter[ch]'")
    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    matching = [
        err
        for err in verify_payload["errors"]
        if err.get("code") == "tests.frozen_instance_not_executed"
        and err.get("nodeid") == "tests/test_matrix.py::test_adapter[ch]"
    ]
    assert matching
    assert matching[0]["outcome"] == "not_collected"


def test_adding_new_parameterized_instance_after_plan_succeeds(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "backends.py").write_text("BACKENDS = ['pg', 'ch']\n", encoding="utf-8")
    (repo / "tests" / "conftest.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))\n"
        "from backends import BACKENDS\n\n"
        "def pytest_generate_tests(metafunc):\n"
        "    if 'db' in metafunc.fixturenames:\n"
        "        metafunc.parametrize('db', BACKENDS)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_matrix.py").write_text(
        "def test_adapter(db: str) -> None:\n    assert bool(db)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan tests")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v2",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--freeze-instances",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")

    (repo / "src" / "backends.py").write_text(
        "BACKENDS = ['pg', 'ch', 'duckdb']\n", encoding="utf-8"
    )
    _git(repo, "add", "src/backends.py")
    _git(repo, "commit", "-m", "add duckdb backend")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_OK, verify_payload


def test_dynamic_pytest_generate_tests_dropped_instance_fails_verify(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "modes.py").write_text("MODES = ['alpha', 'beta']\n", encoding="utf-8")
    (repo / "tests" / "conftest.py").write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))\n"
        "from modes import MODES\n\n"
        "def pytest_generate_tests(metafunc):\n"
        "    if 'mode' in metafunc.fixturenames:\n"
        "        metafunc.parametrize('mode', MODES)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_dynamic.py").write_text(
        "def test_mode(mode: str) -> None:\n    assert len(mode) > 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan dynamic")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v2",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--freeze-instances",
        ],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")

    (repo / "src" / "modes.py").write_text("MODES = ['alpha']\n", encoding="utf-8")
    _git(repo, "add", "src/modes.py")
    _git(repo, "commit", "-m", "drop beta mode")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in verify_payload["errors"]]
    assert "tests.frozen_instance_not_executed" in codes


def test_unmapped_openspec_delta_scenario_fails_traceability(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    delta_spec = repo / "openspec" / "changes" / "demo-v2" / "specs" / "metrics" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "## ADDED Requirements\n\n"
        "### Requirement: Row Count Metric\n"
        "The metric SHALL count rows.\n\n"
        "#### Scenario: Empty dataset returns zero\n"
        "- **WHEN** dataset is empty\n"
        "- **THEN** count is 0\n\n"
        "#### Scenario: Unmapped edge case\n"
        "- **WHEN** dataset is null\n"
        "- **THEN** error is raised\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_count.py").write_text(
        "def test_empty() -> None:\n    assert 0 == 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan delta")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v2", "--base", base_sha, "--head", plan_sha],
    )
    assert code == EXIT_OK

    acc_path = repo / "openspec" / "changes" / "demo-v2" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["schema_version"] = 2
    acc_doc["requirements"] = {
        "MET-001": {
            "spec": "openspec/changes/demo-v2/specs/metrics/spec.md",
            "scenarios": {
                "MET-101": {
                    "title": "Empty dataset returns zero",
                    "checks": [{"kind": "pytest", "nodeid": "tests/test_count.py::test_empty"}],
                }
            },
        }
    }
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add v2 acceptance")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in verify_payload["errors"]]
    assert "traceability.unmapped_scenario" in codes


def test_applicability_matrix_explicit_unsupported_passes_and_skipped_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    delta_spec = repo / "openspec" / "changes" / "demo-v2" / "specs" / "metrics" / "spec.md"
    delta_spec.parent.mkdir(parents=True, exist_ok=True)
    delta_spec.write_text(
        "## ADDED Requirements\n\n"
        "### Requirement: Quantile Metric\n"
        "Compute quantiles across backends.\n\n"
        "#### Scenario: Quantile approximation\n"
        "- **WHEN** backend computes quantile\n"
        "- **THEN** value matches reference\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_quantile.py").write_text(
        "import os\n"
        "import pytest\n\n"
        "@pytest.mark.parametrize('backend', ['postgres', 'clickhouse'])\n"
        "def test_approx(backend: str) -> None:\n"
        "    if backend == 'clickhouse' and os.environ.get('CUSTOS_TEST_SKIP_CH') == '1':\n"
        "        pytest.skip('clickhouse unavailable')\n"
        "    assert backend in ('postgres', 'clickhouse')\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan matrix")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, _ = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v2", "--base", base_sha, "--head", plan_sha],
    )
    assert code == EXIT_OK

    acc_path = repo / "openspec" / "changes" / "demo-v2" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["schema_version"] = 2
    acc_doc["dimensions"] = {"backend": ["postgres", "clickhouse", "duckdb"]}
    acc_doc["requirements"] = {
        "MET-002": {
            "spec": "openspec/changes/demo-v2/specs/metrics/spec.md",
            "scenarios": {
                "MET-201": {
                    "title": "Quantile approximation",
                    "applies_to": {"backend": ["postgres", "clickhouse"]},
                    "excluded": [
                        {
                            "coords": {"backend": "duckdb"},
                            "status": "unsupported",
                            "reason": "DuckDB quantile planned for next milestone",
                        }
                    ],
                    "checks": [
                        {
                            "kind": "pytest",
                            "nodeid": "tests/test_quantile.py::test_approx[{backend}]",
                        }
                    ],
                }
            },
        }
    }
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit v2 matrix")

    # Happy path: postgres & clickhouse PASS, duckdb explicitly UNSUPPORTED.
    code, pass_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_OK, pass_payload
    matrix_cells = pass_payload["data"]["matrix"]["obligations"]
    by_backend = {cell["coords"]["backend"]: cell["state"] for cell in matrix_cells}
    assert by_backend == {
        "postgres": "PASSED",
        "clickhouse": "PASSED",
        "duckdb": "UNSUPPORTED",
    }

    # Adversarial path: clickhouse runtime-skipped must NEVER pass as UNSUPPORTED.
    monkeypatch.setenv("CUSTOS_TEST_SKIP_CH", "1")
    code, fail_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in fail_payload["errors"]]
    assert "obligation.unsatisfied" in codes


def test_evidence_reports_affected_guarantees_with_plan(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    (repo / "tests" / "test_count.py").write_text(
        "def test_empty() -> None:\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    acc_path = repo / "openspec" / "changes" / "demo-v2" / "acceptance.yaml"
    acc_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "change": "demo-v2",
                "profile": "pure",
                "risk_tier": "R2",
                "requirements": {
                    "MET-001": {
                        "scenarios": {
                            "MET-101": {
                                "title": "Empty dataset returns zero",
                                "checks": [
                                    {
                                        "kind": "pytest",
                                        "nodeid": "tests/test_count.py::test_empty",
                                    }
                                ],
                            }
                        }
                    }
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline with traced test")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_count.py").write_text(
        "def test_empty() -> None:\n    assert 1 >= 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_count.py")
    _git(repo, "commit", "-m", "weaken traced test")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "evidence",
            "--base",
            base_sha,
            "--plan",
            str(acc_path),
        ],
    )
    assert code == EXIT_FAIL
    affected = payload["data"]["affected_guarantees"]
    assert any(
        item["requirement"] == "MET-001" and item["scenario"] == "MET-101" for item in affected
    )


def test_archive_check_detects_broken_traceability(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    main_spec = repo / "openspec" / "specs" / "metrics" / "spec.md"
    main_spec.parent.mkdir(parents=True, exist_ok=True)
    main_spec.write_text(
        "# metrics Specification\n\n"
        "## Purpose\n\n"
        "Metrics verification.\n\n"
        "## Requirements\n\n"
        "### Requirement: Row Count\n"
        "Count rows.\n",
        encoding="utf-8",
    )
    arch_dir = repo / "openspec" / "changes" / "archive" / "2027-01-02-demo-v2"
    arch_dir.mkdir(parents=True, exist_ok=True)
    (arch_dir / "tasks.md").write_text("- [x] Done\n", encoding="utf-8")
    (arch_dir / "acceptance.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "change": "demo-v2",
                "profile": "pure",
                "risk_tier": "R1",
                "requirements": {
                    "MET-001": {
                        "spec": "openspec/specs/metrics/spec.md",
                        "scenarios": {
                            "MET-101": {
                                "title": "Lost scenario title",
                                "checks": [],
                            }
                        },
                    }
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "archived with missing scenario")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "archive-check",
            "2027-01-02-demo-v2",
            "--base",
            base_sha,
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in payload["errors"]]
    assert "archive.traceability_broken" in codes


def test_strict_receipt_base_sha_and_mutate_base_flag(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_feature.py").write_text(
        "def test_feature() -> None:\n    assert 2 == 2\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_feature.py")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")
    code, _ = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v2", "--base", base_sha, "--head", plan_sha],
    )
    assert code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit plan")

    (repo / "src" / "app.py").write_text("VALUE = 3\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "implement")
    head_sha = _git(repo, "rev-parse", "HEAD")

    # 1. verify receipt missing base_sha must be rejected by custos accept.
    bad_receipt = tmp_path / "verify_no_base.json"
    bad_receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "stage": "local",
                "head_sha": head_sha,
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )
    code, accept_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(bad_receipt),
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in accept_payload["errors"]]
    assert "accept.receipt_sha_mismatch" in codes

    # 2. custos mutate --base BASE --write-receipt records base_sha.
    mut_cfg = tmp_path / "mutations.yaml"
    mut_cfg.write_text(
        yaml.safe_dump(
            {
                "suites": {
                    "core": [
                        {
                            "name": "sample",
                            "expected_healthy": {"ok": True},
                            "expected_fault": {"ok": False},
                            "baseline_cmd": [
                                sys.executable,
                                "-c",
                                "import json; print(json.dumps({'ok': True}))",
                            ],
                            "mutated_cmd": [
                                sys.executable,
                                "-c",
                                "import json; print(json.dumps({'ok': False}))",
                            ],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    mut_receipt = tmp_path / "mutate_receipt.json"
    code, mut_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "mutate",
            "--base",
            base_sha,
            "--config",
            str(mut_cfg),
            "--write-receipt",
            str(mut_receipt),
        ],
    )
    assert code == EXIT_OK, mut_payload
    written = json.loads(mut_receipt.read_text(encoding="utf-8"))
    assert written["base_sha"] == base_sha
    assert written["head_sha"] == head_sha


def test_schema_version_1_backward_compatibility(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = _init_pytest_repo(tmp_path)
    base_sha = _git(repo, "rev-parse", "HEAD")
    (repo / "tests" / "test_v1.py").write_text(
        "def test_v1() -> None:\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_v1.py")
    _git(repo, "commit", "-m", "plan v1")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, plan_payload = _run_cli(
        capsys,
        ["--repo", str(repo), "plan", "demo-v2", "--base", base_sha, "--head", plan_sha],
    )
    assert code == EXIT_OK
    acc_path = repo / "openspec" / "changes" / "demo-v2" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert acc_doc["schema_version"] == 1
    assert "frozen_instances" not in acc_doc
    assert plan_payload["status"] == "pass"

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit v1 plan")

    (repo / "src" / "app.py").write_text("VALUE = 10\n", encoding="utf-8")
    _git(repo, "add", "src/app.py")
    _git(repo, "commit", "-m", "implement v1")

    code, verify_payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
        ],
    )
    assert code == EXIT_OK, verify_payload
