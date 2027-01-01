"""Stage-0 independent tests for risk-gated OpenSpec verification on temporary Git repos."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK
from custos.config import load_config
from custos.gate import (
    run_accept,
    run_archive_check,
    run_doctor,
    run_plan,
    run_tier,
    run_verify,
)
from custos.mutations import run_mutate
from custos.schemas import (
    PROFILES,
    load_acceptance_template,
    load_default_openspec_schema,
)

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
    assert ok.data["checks"]["tests"]["python"] == os.path.abspath(sys.executable)  # noqa: PTH100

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


def test_verify_detects_tampered_acceptance_yaml_using_git_plan_source_of_truth(
    tmp_path: Path,
) -> None:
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
    _git(repo, "commit", "-m", "freeze plan test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    plan_res = run_plan(
        repo, cfg, change="demo", base=base, head=plan_sha, profile="pure", declared_tier="R2"
    )
    assert plan_res.exit_code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit acceptance plan")

    # Adversarially weaken BOTH the frozen test AND acceptance.yaml to forge matching hashes.
    test_file.write_text(
        "import unittest\n\n"
        "class TestContract(unittest.TestCase):\n"
        "    def test_frozen_invariant(self):\n"
        "        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    acc_path = repo / "openspec" / "changes" / "demo" / "acceptance.yaml"
    acc_text = acc_path.read_text(encoding="utf-8")
    acc_path.write_text(acc_text.replace("body_hash: ", "body_hash: forged-"), encoding="utf-8")
    (repo / "src" / "app").mkdir(parents=True)
    (repo / "src" / "app" / "core.py").write_text("X = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "tamper acceptance and weaken test")

    # With explicit --frozen PLAN, Git objects at PLAN must catch BOTH tampering and weakening.
    res_explicit = run_verify(repo, cfg, change="demo", base=base, frozen=plan_sha)
    assert res_explicit.exit_code == EXIT_FAIL
    codes_explicit = {err["code"] for err in res_explicit.errors}
    assert "plan.acceptance_tampered" in codes_explicit
    assert "plan.frozen_test_modified" in codes_explicit

    # Even without --frozen, reconstructing from acceptance.yaml's plan_sha must catch tampering.
    res_implicit = run_verify(repo, cfg, change="demo", base=base)
    assert res_implicit.exit_code == EXIT_FAIL
    codes_implicit = {err["code"] for err in res_implicit.errors}
    assert "plan.acceptance_tampered" in codes_implicit
    assert "plan.frozen_test_modified" in codes_implicit


def test_verify_rejects_broken_base_plan_head_ancestry(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    # Create a side branch commit that is NOT an ancestor of the main branch HEAD.
    _git(repo, "checkout", "-b", "side")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_side.py").write_text(
        "import unittest\n\n"
        "class TestSide(unittest.TestCase):\n"
        "    def test_side_contract(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "side plan commit")
    side_plan_sha = _git(repo, "rev-parse", "HEAD")

    _git(repo, "checkout", "-")
    (repo / "src" / "app").mkdir(parents=True)
    (repo / "src" / "app" / "core.py").write_text("X = 2\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "main impl without side plan")

    cfg = load_config(repo)
    res = run_verify(repo, cfg, base=base, frozen=side_plan_sha, declared_tier="R2")
    assert res.exit_code == EXIT_FAIL
    assert any(err["code"] == "plan.invalid_ancestry" for err in res.errors)


def test_plan_and_verify_reject_empty_frozen_tests_at_r2_unless_justified(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "app").mkdir(parents=True)
    (repo / "src" / "app" / "core.py").write_text("X = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "no tests added")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    empty_plan = run_plan(
        repo, cfg, change="demo", base=base, head=plan_sha, profile="pure", declared_tier="R2"
    )
    assert empty_plan.exit_code == EXIT_FAIL
    assert any(err["code"] == "plan.empty_frozen_tests" for err in empty_plan.errors)

    # Explicit justification allows an empty plan and records it for verify.
    justified_plan = run_plan(
        repo,
        cfg,
        change="demo",
        base=base,
        head=plan_sha,
        profile="pure",
        declared_tier="R2",
        allow_empty_reason="Pure metadata update with no executable contract",
    )
    assert justified_plan.exit_code == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit justified empty plan")

    (repo / "tests").mkdir()
    (repo / "tests" / "test_smoke.py").write_text(
        "import unittest\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_smoke(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add smoke test")

    ok_res = run_verify(repo, cfg, change="demo", base=base, frozen=plan_sha)
    assert ok_res.exit_code == EXIT_OK


def test_verify_reports_verification_scope_and_remaining_obligations(tmp_path: Path) -> None:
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
    _git(repo, "commit", "-m", "plan test")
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
    _git(repo, "commit", "-m", "record acceptance")

    (repo / "src" / "storage").mkdir(parents=True)
    (repo / "src" / "storage" / "wal.py").write_text("WAL = True\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "impl storage")
    head_sha = _git(repo, "rev-parse", "HEAD")

    review = tmp_path / "review.json"
    review.write_text(
        json.dumps({"base_sha": base, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    res_r3 = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, review_path=str(review)
    )
    assert res_r3.exit_code == EXIT_OK
    assert res_r3.data["verification_scope"] == "stage:local"
    assert res_r3.data["remaining_obligations"] == ["stage:stand", "mutate"]

    res_r4 = run_verify(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        declared_tier="R4",
    )
    assert res_r4.exit_code == EXIT_OK
    assert res_r4.data["remaining_obligations"] == ["stage:stand", "mutate", "dual_run"]


def test_verify_pytest_rejects_skipped_or_uncollected_frozen_test(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="pytest")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    (repo / "tests" / "test_contract.py").write_text(
        "def test_frozen_contract():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze pytest contract")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    assert (
        run_plan(
            repo, cfg, change="demo", base=base, head=plan_sha, profile="pure", declared_tier="R2"
        ).exit_code
        == EXIT_OK
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "record acceptance")

    # Runtime conftest skip: pytest exits 0, but the frozen test was skipped!
    conftest = repo / "tests" / "conftest.py"
    conftest.write_text(
        "import pytest\n\n"
        "def pytest_collection_modifyitems(items):\n"
        "    for item in items:\n"
        "        item.add_marker(pytest.mark.skip(reason='missing dep'))\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "skip frozen test at runtime")

    skip_res = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, runner_python=sys.executable
    )
    assert skip_res.exit_code == EXIT_FAIL
    assert skip_res.data["checks"]["tests"]["passed"] is True
    assert any(
        err["code"] == "tests.frozen_not_executed" and err.get("outcome") == "skipped"
        for err in skip_res.errors
    )

    # Runtime conftest deselection: pytest runs another test, frozen test is not collected!
    (repo / "tests" / "test_other.py").write_text(
        "def test_other():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    conftest.write_text(
        "def pytest_collection_modifyitems(items):\n"
        "    items[:] = [i for i in items if i.name != 'test_frozen_contract']\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "deselect frozen test at runtime")

    uncollected_res = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, runner_python=sys.executable
    )
    assert uncollected_res.exit_code == EXIT_FAIL
    assert uncollected_res.data["checks"]["tests"]["passed"] is True
    assert any(
        err["code"] == "tests.frozen_not_executed" and err.get("outcome") == "not_collected"
        for err in uncollected_res.errors
    )

    # Removing the conftest sabotage allows the frozen test to execute and pass.
    conftest.write_text("# clean conftest\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "restore clean execution")

    pass_res = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, runner_python=sys.executable
    )
    assert pass_res.exit_code == EXIT_OK


def test_verify_stage_stand_skips_local_tests_and_stage_all_runs_both_once(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    pyproject = repo / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            'default_tier = "R2"',
            'default_tier = "R2"\nstand_commands = [["{python}", "-c", "print(99)"]]',
        ),
        encoding="utf-8",
    )
    (repo / "tests").mkdir()
    failing_test = repo / "tests" / "test_local_only.py"
    failing_test.write_text(
        "import unittest\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_broken_local(self):\n"
        "        self.assertEqual(1, 2)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "setup stand and failing local test")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "skills" / "demo").mkdir(parents=True)
    (repo / "skills" / "demo" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "touch r1 skill")

    cfg = load_config(repo)
    # --stage stand must NOT execute the failing local test suite.
    stand_res = run_verify(
        repo,
        cfg,
        base=base,
        stage="stand",
        declared_tier="R1",
        runner_python=sys.executable,
    )
    assert stand_res.exit_code == EXIT_OK
    assert "local" not in stand_res.data["checks"]
    assert "tests" not in stand_res.data["checks"]
    assert stand_res.data["checks"]["stand"][0]["passed"] is True

    # Fix local test and run --stage all at R3: runs local + stand once and clears stage:stand.
    failing_test.write_text(
        "import unittest\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_broken_local(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fix local test")
    base2 = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_storage.py").write_text(
        "import unittest\n\n"
        "class TestStorage(unittest.TestCase):\n"
        "    def test_frozen_storage(self):\n"
        "        self.assertEqual(2, 2)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan storage test")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    assert (
        run_plan(
            repo,
            cfg,
            change="demo",
            base=base2,
            head=plan_sha,
            profile="storage",
            declared_tier="R3",
        ).exit_code
        == EXIT_OK
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "record acceptance")
    head_sha = _git(repo, "rev-parse", "HEAD")

    review = tmp_path / "review.json"
    review.write_text(
        json.dumps({"base_sha": base2, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )

    all_res = run_verify(
        repo,
        cfg,
        change="demo",
        base=base2,
        frozen=plan_sha,
        stage="all",
        review_path=str(review),
        runner_python=sys.executable,
    )
    assert all_res.exit_code == EXIT_OK
    assert all_res.data["verification_scope"] == "stage:all"
    assert all_res.data["remaining_obligations"] == ["mutate"]
    assert all_res.data["checks"]["local"]["passed"] is True
    assert all_res.data["checks"]["stand"][0]["passed"] is True


def test_accept_aggregates_sha_bound_receipts_for_r3_and_r4_and_rejects_stale_or_missing(
    tmp_path: Path,
) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    pyproject = repo / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8").replace(
            'default_tier = "R2"',
            'default_tier = "R2"\nstand_commands = [["{python}", "-c", "print(1)"]]',
        ),
        encoding="utf-8",
    )
    py = sys.executable.replace("\\", "/")
    (repo / "custos.mutations.yaml").write_text(
        f"""
suites:
  core:
    - name: check-invariant
      expected_healthy: 1
      expected_fault: 0
      baseline_cmd: ["{py}", "-c", "print(1)"]
      mutated_cmd: ["{py}", "-c", "print(0)"]
""".strip(),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "configure stand and mutations")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests").mkdir()
    (repo / "tests" / "test_storage.py").write_text(
        "import unittest\n\n"
        "class TestStorage(unittest.TestCase):\n"
        "    def test_wal(self):\n"
        "        self.assertEqual(1, 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze storage test")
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

    review = tmp_path / "review.json"
    review.write_text(
        json.dumps({"base_sha": base, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    local_rcpt = tmp_path / "local.json"
    stand_rcpt = tmp_path / "stand.json"
    mutate_rcpt = tmp_path / "mutate.json"

    assert (
        run_verify(
            repo,
            cfg,
            change="demo",
            base=base,
            frozen=plan_sha,
            stage="local",
            review_path=str(review),
            runner_python=sys.executable,
            write_receipt=str(local_rcpt),
        ).exit_code
        == EXIT_OK
    )
    assert (
        run_verify(
            repo,
            cfg,
            change="demo",
            base=base,
            frozen=plan_sha,
            stage="stand",
            review_path=str(review),
            runner_python=sys.executable,
            write_receipt=str(stand_rcpt),
        ).exit_code
        == EXIT_OK
    )
    assert run_mutate(repo, cfg, suite="core", write_receipt=str(mutate_rcpt)).exit_code == EXIT_OK

    # Missing mutate receipt must fail R3 acceptance.
    missing_res = run_accept(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        receipt_paths=[str(local_rcpt), str(stand_rcpt)],
    )
    assert missing_res.exit_code == EXIT_FAIL
    assert missing_res.data["accepted"] is False
    assert "mutate" in missing_res.data["missing_obligations"]
    assert any(err["code"] == "accept.missing_obligation" for err in missing_res.errors)

    # Stale receipt SHA must be rejected.
    stale_rcpt = tmp_path / "stale_mutate.json"
    stale_doc = json.loads(mutate_rcpt.read_text(encoding="utf-8"))
    stale_doc["head_sha"] = plan_sha
    stale_rcpt.write_text(json.dumps(stale_doc), encoding="utf-8")
    stale_res = run_accept(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        receipt_paths=[str(local_rcpt), str(stand_rcpt), str(stale_rcpt)],
    )
    assert stale_res.exit_code == EXIT_FAIL
    assert stale_res.data["accepted"] is False
    assert any(err["code"] == "accept.receipt_sha_mismatch" for err in stale_res.errors)

    # All R3 receipts matching BASE..HEAD must pass.
    r3_ok = run_accept(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        receipt_paths=[str(local_rcpt), str(stand_rcpt), str(mutate_rcpt)],
    )
    assert r3_ok.exit_code == EXIT_OK
    assert r3_ok.data["accepted"] is True
    assert r3_ok.data["missing_obligations"] == []

    # R4 requires an additional dual_run receipt.
    r4_missing = run_accept(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        declared_tier="R4",
        receipt_paths=[str(local_rcpt), str(stand_rcpt), str(mutate_rcpt)],
    )
    assert r4_missing.exit_code == EXIT_FAIL
    assert "dual_run" in r4_missing.data["missing_obligations"]

    dual_rcpt = tmp_path / "dual_run.json"
    dual_rcpt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "dual_run",
                "base_sha": base,
                "head_sha": head_sha,
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )
    r4_ok = run_accept(
        repo,
        cfg,
        change="demo",
        base=base,
        frozen=plan_sha,
        review_path=str(review),
        declared_tier="R4",
        receipt_paths=[str(local_rcpt), str(stand_rcpt), str(mutate_rcpt), str(dual_rcpt)],
    )
    assert r4_ok.exit_code == EXIT_OK
    assert r4_ok.data["accepted"] is True


def test_archive_check_verifies_delta_scenarios_preserved_in_main_specs(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    arch_dir = repo / "openspec" / "changes" / "archive" / "2027-01-01-demo"
    (arch_dir / "specs" / "example").mkdir(parents=True)
    (arch_dir / "tasks.md").write_text("- [x] Done\n", encoding="utf-8")
    (arch_dir / "specs" / "example" / "spec.md").write_text(
        "# Spec Delta\n\n"
        "## ADDED Requirements\n\n"
        "### Requirement: Example Guarantee\n"
        "The system SHALL uphold example guarantees.\n\n"
        "#### Scenario: Preserved guarantee\n"
        "- **WHEN** event A happens\n"
        "- **THEN** outcome A holds\n\n"
        "#### Scenario: Lost guarantee\n"
        "- **WHEN** event B happens\n"
        "- **THEN** outcome B holds\n",
        encoding="utf-8",
    )

    main_spec = repo / "openspec" / "specs" / "example" / "spec.md"
    main_spec.parent.mkdir(parents=True)
    main_spec.write_text(
        "# example Specification\n\n"
        "## Requirements\n\n"
        "### Requirement: Example Guarantee\n"
        "The system SHALL uphold example guarantees.\n\n"
        "#### Scenario: Preserved guarantee\n"
        "- **WHEN** event A happens\n"
        "- **THEN** outcome A holds\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "archive with lost scenario")

    cfg = load_config(repo)
    lost_res = run_archive_check(repo, cfg, archived="2027-01-01-demo", base=base)
    assert lost_res.exit_code == EXIT_FAIL
    assert any(
        err["code"] == "archive.scenario_lost" and "Lost guarantee" in err["message"]
        for err in lost_res.errors
    )

    main_spec.write_text(
        main_spec.read_text(encoding="utf-8")
        + "\n#### Scenario: Lost guarantee\n"
        + "- **WHEN** event B happens\n"
        + "- **THEN** outcome B holds\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "restore lost scenario in main spec")

    ok_res = run_archive_check(repo, cfg, archived="2027-01-01-demo", base=base)
    assert ok_res.exit_code == EXIT_OK


def test_verify_pytest_distinguishes_same_named_tests_across_modules(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _init_project(tmp_path, runner="pytest")
    base = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "pg").mkdir(parents=True)
    (repo / "tests" / "ch").mkdir(parents=True)
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "pg" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "ch" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "pg" / "test_metric.py").write_text(
        "def test_count():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    (repo / "tests" / "ch" / "test_metric.py").write_text(
        "def test_count():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "freeze same-named tests in pg and ch modules")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    cfg = load_config(repo)
    assert (
        run_plan(
            repo, cfg, change="demo", base=base, head=plan_sha, profile="pure", declared_tier="R2"
        ).exit_code
        == EXIT_OK
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "record acceptance plan")

    # Ignore tests/ch via PYTEST_ADDOPTS: tests/pg/test_metric.py::test_count must NOT
    # satisfy tests/ch/test_metric.py::test_count.
    monkeypatch.setenv("PYTEST_ADDOPTS", "--ignore=tests/ch")
    ignored_res = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, runner_python=sys.executable
    )
    assert ignored_res.exit_code == EXIT_FAIL
    assert any(
        err["code"] == "tests.frozen_not_executed"
        and err.get("path") == "tests/ch/test_metric.py"
        and err.get("test") == "test_count"
        and err.get("outcome") == "not_collected"
        for err in ignored_res.errors
    )

    # Without ignoring tests/ch, both modules execute and verification passes.
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    ok_res = run_verify(
        repo, cfg, change="demo", base=base, frozen=plan_sha, runner_python=sys.executable
    )
    assert ok_res.exit_code == EXIT_OK


def test_doctor_reports_custos_runtime_provenance_without_absolute_paths(tmp_path: Path) -> None:
    repo = _init_project(tmp_path)
    cfg = load_config(repo)
    res = run_doctor(repo, cfg)
    prov = res.data["custos"]
    assert isinstance(prov["version"], str)
    assert isinstance(prov["editable"], bool)
    assert prov["git_sha"] is None or isinstance(prov["git_sha"], str)
    assert prov["dirty"] is None or isinstance(prov["dirty"], bool)
    for val in prov.values():
        if isinstance(val, str):
            assert "\\" not in val
            assert "/" not in val


def test_archive_check_rejects_placeholder_purpose_in_synced_spec(tmp_path: Path) -> None:
    repo = _init_project(tmp_path, runner="unittest")
    base = _git(repo, "rev-parse", "HEAD")

    arch_dir = repo / "openspec" / "changes" / "archive" / "2027-01-02-newcap"
    (arch_dir / "specs" / "newcap").mkdir(parents=True)
    (arch_dir / "tasks.md").write_text("- [x] Done\n", encoding="utf-8")
    (arch_dir / "specs" / "newcap" / "spec.md").write_text(
        "# Spec Delta\n\n"
        "## ADDED Requirements\n\n"
        "### Requirement: New Cap\n"
        "The system SHALL provide newcap.\n\n"
        "#### Scenario: Works\n"
        "- **WHEN** called\n"
        "- **THEN** succeeds\n",
        encoding="utf-8",
    )

    main_spec = repo / "openspec" / "specs" / "newcap" / "spec.md"
    main_spec.parent.mkdir(parents=True)
    main_spec.write_text(
        "# newcap Specification\n\n"
        "## Purpose\n\n"
        "TBD - created by archiving change newcap.\n\n"
        "## Requirements\n\n"
        "### Requirement: New Cap\n"
        "The system SHALL provide newcap.\n\n"
        "#### Scenario: Works\n"
        "- **WHEN** called\n"
        "- **THEN** succeeds\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "archive with TBD purpose placeholder")

    cfg = load_config(repo)
    bad_res = run_archive_check(repo, cfg, archived="2027-01-02-newcap", base=base)
    assert bad_res.exit_code == EXIT_FAIL
    assert any(err["code"] == "archive.purpose_placeholder" for err in bad_res.errors)

    main_spec.write_text(
        main_spec.read_text(encoding="utf-8").replace(
            "TBD - created by archiving change newcap.",
            "Provide deterministic newcap behavior.",
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fill purpose section")

    ok_res = run_archive_check(repo, cfg, archived="2027-01-02-newcap", base=base)
    assert ok_res.exit_code == EXIT_OK
