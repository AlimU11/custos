"""Stage-0 independent tests for risk-gated OpenSpec verification on temporary Git repos."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK
from custos.config import load_config
from custos.gate import run_archive_check, run_doctor, run_plan, run_tier, run_verify
from custos.schemas import (
    PROFILES,
    load_acceptance_template,
    load_default_openspec_schema,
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


def _init_project(tmp_path: Path, *, with_openspec: bool = True, runner: str = "unittest") -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        f"""
[tool.custos]
runner = "{runner}"
openspec = true
default_tier = "R2"

[tool.custos.risk_floor]
"README.md" = "R0"
"skills/**" = "R1"
"src/app/**" = "R2"
"src/storage/**" = "R3"
"src/gate.py" = "R4"
""".strip(),
        encoding="utf-8",
    )
    (repo / "README.md").write_text("# Sample\n", encoding="utf-8")
    if with_openspec:
        (repo / "openspec").mkdir()
        (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
        (repo / "openspec" / "changes" / "demo").mkdir(parents=True)
        (repo / "openspec" / "changes" / "demo" / "proposal.md").write_text(
            "# Demo\n", encoding="utf-8"
        )
        (repo / "openspec" / "changes" / "demo" / "tasks.md").write_text(
            "- [x] Done\n", encoding="utf-8"
        )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def test_bundled_schemas_and_acceptance_profiles_exist() -> None:
    schema = load_default_openspec_schema()
    assert schema["name"] == "spec-driven"
    assert set(PROFILES) == {"pure", "io", "storage", "optimizer", "cli"}
    for profile in PROFILES:
        tpl = load_acceptance_template(profile)
        assert tpl["profile"] == profile
        assert "checks" in tpl


def test_doctor_rejects_parent_openspec_root_outside_checkout(tmp_path: Path) -> None:
    parent_openspec = tmp_path / "openspec"
    parent_openspec.mkdir()
    (parent_openspec / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")

    repo = _init_project(tmp_path, with_openspec=False)
    cfg = load_config(repo)
    res = run_doctor(repo, cfg)
    assert res.exit_code == EXIT_FAIL
    assert any(err["code"] == "openspec.parent_root_rejected" for err in res.errors)


def test_tier_allows_escalation_and_rejects_downgrade(tmp_path: Path) -> None:
    repo = _init_project(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo").mkdir(parents=True)
    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add skill")

    cfg = load_config(repo)
    escalated = run_tier(repo, cfg, base=base, declared="R2")
    assert escalated.exit_code == EXIT_OK
    assert escalated.data["floor_tier"] == "R1"
    assert escalated.data["effective_tier"] == "R2"

    (repo / "src" / "storage").mkdir(parents=True)
    (repo / "src" / "storage" / "engine.py").write_text("VAL = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "touch storage")

    downgraded = run_tier(repo, cfg, base=base, declared="R2")
    assert downgraded.exit_code == EXIT_FAIL
    assert downgraded.errors[0]["code"] == "risk.downgrade_forbidden"


def test_plan_and_verify_append_only_frozen_tests_and_weakening_rejection(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    test_file = repo / "tests" / "test_contract.py"
    test_file.write_text(
        "import unittest\n\n"
        "class TestContract(unittest.TestCase):\n"
        "    def test_frozen_invariant(self):\n"
        "        self.assertEqual(2 + 2, 4)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze plan tests")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo, cfg, change="demo", base=base, head=plan_sha, profile="pure", declared_tier="R2"
    )
    assert plan_res.exit_code == EXIT_OK
    assert plan_res.data["frozen_test_count"] == 1
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "record acceptance plan")

    # Adding a new counterexample test after PLAN must succeed.
    test_file.write_text(
        "import unittest\n\n"
        "class TestContract(unittest.TestCase):\n"
        "    def test_frozen_invariant(self):\n"
        "        self.assertEqual(2 + 2, 4)\n\n"
        "    def test_extra_counterexample(self):\n"
        "        self.assertEqual(3 + 3, 6)\n",
        encoding="utf-8",
    )
    (repo / "src" / "app").mkdir(parents=True)
    (repo / "src" / "app" / "core.py").write_text("X = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "implement and add extra test")

    ok_res = run_verify(repo, cfg, change="demo", base=base, frozen=plan_sha)
    assert ok_res.exit_code == EXIT_OK
    assert ok_res.status == "pass"

    # Weakening the frozen test must fail with plan.frozen_test_modified.
    test_file.write_text(
        "import unittest\n\n"
        "class TestContract(unittest.TestCase):\n"
        "    def test_frozen_invariant(self):\n"
        "        self.assertTrue(True)\n\n"
        "    def test_extra_counterexample(self):\n"
        "        self.assertEqual(3 + 3, 6)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "weaken frozen test")

    bad_res = run_verify(repo, cfg, change="demo", base=base, frozen=plan_sha)
    assert bad_res.exit_code == EXIT_FAIL
    assert any(err["code"] == "plan.frozen_test_modified" for err in bad_res.errors)


def test_verify_r3_requires_exact_sha_bound_review_json(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    (repo / "tests" / "test_storage.py").write_text(
        "import unittest\n\n"
        "class TestStorage(unittest.TestCase):\n"
        "    def test_ok(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan storage test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    assert (
        run_plan(
            repo,
            cfg,
            change="demo",
            base=base,
            head=plan_sha,
            profile="storage",
            declared_tier="R3",
        ).exit_code
        == EXIT_OK
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance")

    (repo / "src" / "storage").mkdir(parents=True)
    (repo / "src" / "storage" / "wal.py").write_text("WAL = True\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "implement storage")
    head_sha = _git(repo, "rev-parse", "HEAD")

    stale_review = tmp_path / "stale_review.json"
    stale_review.write_text(
        json.dumps({"base_sha": base, "reviewed_sha": plan_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    stale_res = run_verify(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(stale_review),
    )
    assert stale_res.exit_code == EXIT_FAIL
    assert any(err["code"] == "review.sha_mismatch" for err in stale_res.errors)

    valid_review = tmp_path / "valid_review.json"
    valid_review.write_text(
        json.dumps({"base_sha": base, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    pass_res = run_verify(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(valid_review),
    )
    assert pass_res.exit_code == EXIT_OK


def test_verify_and_archive_check_reject_dirty_checkout_and_incomplete_archive(
    tmp_path: Path,
) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    arch_dir = repo / "openspec" / "changes" / "archive" / "2027-01-01-demo"
    arch_dir.mkdir(parents=True)
    (arch_dir / "proposal.md").write_text("# Demo\n", encoding="utf-8")
    (arch_dir / "tasks.md").write_text("- [ ] Unfinished\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "archive with unfinished task")

    cfg = load_config(repo)
    arch_fail = run_archive_check(repo, cfg, archived="2027-01-01-demo", base=base)
    assert arch_fail.exit_code == EXIT_FAIL
    assert any(err["code"] == "archive.incomplete_tasks" for err in arch_fail.errors)

    (repo / "README.md").write_text("# Dirty\n", encoding="utf-8")
    dirty_res = run_verify(repo, cfg, base=base)
    assert dirty_res.exit_code == EXIT_ERROR
    assert dirty_res.errors[0]["code"] == "git.dirty_checkout"


def test_verify_uses_configured_runner_python_and_errors_when_missing(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_ok.py").write_text(
        "import unittest\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_one(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add base test")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo").mkdir(parents=True)
    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add r1 skill")

    cfg = load_config(repo)
    ok = run_verify(repo, cfg, base=base, declared_tier="R1", runner_python=sys.executable)
    assert ok.exit_code == EXIT_OK
    assert ok.data["checks"]["tests"]["python"] == str(Path(sys.executable).resolve())

    missing = run_verify(
        repo,
        cfg,
        base=base,
        declared_tier="R1",
        runner_python=str(tmp_path / "no-such-python"),
    )
    assert missing.exit_code == EXIT_ERROR
    assert missing.errors[0]["code"] == "tests.runner_python_missing"


def test_verify_stand_stage_runs_configured_stand_commands(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_ok.py").write_text(
        "import unittest\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_one(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add base test")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo").mkdir(parents=True)
    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add r1 skill")

    # Unconfigured stand_commands fails with exit code 2.
    cfg_empty = load_config(repo)
    unconfigured = run_verify(
        repo,
        cfg_empty,
        base=base,
        stage="stand",
        declared_tier="R1",
        runner_python=sys.executable,
    )
    assert unconfigured.exit_code == EXIT_ERROR
    assert unconfigured.errors[0]["code"] == "stand.commands_unconfigured"

    # Passing stand command with {python} placeholder succeeds.
    pyproject = repo / "pyproject.toml"
    base_toml = pyproject.read_text(encoding="utf-8")
    pyproject.write_text(
        base_toml.replace(
            'default_tier = "R2"',
            'default_tier = "R2"\nstand_commands = [["{python}", "-c", "print(42)"]]',
        ),
        encoding="utf-8",
    )
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "-m", "configure passing stand command")
    base_for_stand = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill v2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "update skill")

    cfg_ok = load_config(repo)
    ok_res = run_verify(
        repo,
        cfg_ok,
        base=base_for_stand,
        stage="stand",
        declared_tier="R1",
        runner_python=sys.executable,
    )
    assert ok_res.exit_code == EXIT_OK
    assert ok_res.data["checks"]["stand"][0]["passed"] is True

    # Failing stand command fails with exit code 1 and stand.command_failed.
    pyproject.write_text(
        base_toml.replace(
            'default_tier = "R2"',
            'default_tier = "R2"\nstand_commands = [["{python}", "-c", "import sys; sys.exit(3)"]]',
        ),
        encoding="utf-8",
    )
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "-m", "configure failing stand command")
    base_for_fail = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill v3\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "update skill again")

    cfg_fail = load_config(repo)
    fail_res = run_verify(
        repo,
        cfg_fail,
        base=base_for_fail,
        stage="stand",
        declared_tier="R1",
        runner_python=sys.executable,
    )
    assert fail_res.exit_code == EXIT_FAIL
    assert any(err["code"] == "stand.command_failed" for err in fail_res.errors)
