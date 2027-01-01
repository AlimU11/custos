"""Independent tests for the 4-state semantic mutation oracle."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

from custos.cli import EXIT_ERROR, EXIT_FAIL, EXIT_OK
from custos.config import CustosConfig
from custos.mutations import (
    MutationCase,
    evaluate_mutation_case,
    evaluate_suite,
    run_mutate,
)

if TYPE_CHECKING:
    from pathlib import Path


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    return repo


def test_evaluate_mutation_case_four_states() -> None:
    killed = evaluate_mutation_case(
        MutationCase(
            name="exact-counterexample",
            expected_healthy={"ok": True, "sum": 10},
            expected_fault={"ok": False, "code": "invariant.broken"},
            baseline_fn=lambda: {"ok": True, "sum": 10},
            mutated_fn=lambda: {"ok": False, "code": "invariant.broken"},
        )
    )
    assert killed.outcome == "KILLED"

    survived = evaluate_mutation_case(
        MutationCase(
            name="unchanged-output",
            expected_healthy=42,
            expected_fault=0,
            baseline_fn=lambda: 42,
            mutated_fn=lambda: 42,
        )
    )
    assert survived.outcome == "SURVIVED"

    invalid = evaluate_mutation_case(
        MutationCase(
            name="broken-baseline",
            expected_healthy=42,
            expected_fault=0,
            baseline_fn=lambda: 99,
            mutated_fn=lambda: 0,
        )
    )
    assert invalid.outcome == "INVALID"

    inconclusive_mismatch = evaluate_mutation_case(
        MutationCase(
            name="wrong-fault",
            expected_healthy=42,
            expected_fault=0,
            baseline_fn=lambda: 42,
            mutated_fn=lambda: -1,
        )
    )
    assert inconclusive_mismatch.outcome == "INCONCLUSIVE"

    def _boom() -> int:
        raise RuntimeError("unexpected crash")

    inconclusive_exc = evaluate_mutation_case(
        MutationCase(
            name="unexpected-exception",
            expected_healthy=42,
            expected_fault=0,
            baseline_fn=lambda: 42,
            mutated_fn=_boom,
        )
    )
    assert inconclusive_exc.outcome == "INCONCLUSIVE"


def test_evaluate_suite_requires_every_case_killed() -> None:
    cases = [
        MutationCase("c1", 1, 0, lambda: 1, lambda: 0),
        MutationCase("c2", 2, 0, lambda: 2, lambda: 2),
    ]
    results, all_killed = evaluate_suite(cases)
    assert [r.outcome for r in results] == ["KILLED", "SURVIVED"]
    assert all_killed is False


def test_run_mutate_cli_enforces_clean_checkout_and_yaml_suite(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    py = sys.executable.replace("\\", "/")
    suite_file = repo / "custos.mutations.yaml"
    suite_file.write_text(
        f"""
suites:
  core:
    - name: check-sum
      expected_healthy: {{"val": 10}}
      expected_fault: {{"val": 0}}
      baseline_cmd: ["{py}", "-c", "print('{{\\"val\\": 10}}')"]
      mutated_cmd: ["{py}", "-c", "print('{{\\"val\\": 0}}')"]
  weak:
    - name: survives
      expected_healthy: 1
      expected_fault: 2
      baseline_cmd: ["{py}", "-c", "print(1)"]
      mutated_cmd: ["{py}", "-c", "print(1)"]
""".strip(),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add mutation suites")

    ok = run_mutate(repo, CustosConfig(), suite="core")
    assert ok.exit_code == EXIT_OK
    assert ok.status == "pass"
    assert ok.data["results"][0]["outcome"] == "KILLED"

    fail = run_mutate(repo, CustosConfig(), suite="weak")
    assert fail.exit_code == EXIT_FAIL
    assert fail.status == "fail"
    assert fail.data["results"][0]["outcome"] == "SURVIVED"

    # Dirty checkout must fail fast with exit code 2
    (repo / "dirty.txt").write_text("untracked\n", encoding="utf-8")
    dirty = run_mutate(repo, CustosConfig(), suite="core")
    assert dirty.exit_code == EXIT_ERROR
    assert dirty.errors[0]["code"] == "git.dirty_checkout"


def test_mutations_enforce_strict_type_equality_and_reject_identical_vectors() -> None:
    # True must NOT equal 1 in baseline or fault comparison.
    bool_vs_int_baseline = evaluate_mutation_case(
        MutationCase(
            name="bool-vs-int-baseline",
            expected_healthy=True,
            expected_fault=False,
            baseline_fn=lambda: 1,
            mutated_fn=lambda: False,
        )
    )
    assert bool_vs_int_baseline.outcome == "INVALID"

    bool_vs_int_fault = evaluate_mutation_case(
        MutationCase(
            name="bool-vs-int-fault",
            expected_healthy={"ok": True},
            expected_fault={"ok": False},
            baseline_fn=lambda: {"ok": True},
            mutated_fn=lambda: {"ok": 0},
        )
    )
    assert bool_vs_int_fault.outcome == "INCONCLUSIVE"

    # Identical expected_healthy and expected_fault must classify as INVALID, never KILLED.
    identical_vectors = evaluate_mutation_case(
        MutationCase(
            name="identical-vectors",
            expected_healthy={"val": 10},
            expected_fault={"val": 10},
            baseline_fn=lambda: {"val": 10},
            mutated_fn=lambda: {"val": 10},
        )
    )
    assert identical_vectors.outcome == "INVALID"


def test_run_mutate_writes_sha_bound_receipt(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    py = sys.executable.replace("\\", "/")
    (repo / "custos.mutations.yaml").write_text(
        f"""
suites:
  core:
    - name: check-sum
      expected_healthy: 10
      expected_fault: 0
      baseline_cmd: ["{py}", "-c", "print(10)"]
      mutated_cmd: ["{py}", "-c", "print(0)"]
""".strip(),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add suite")
    head_sha = _git(repo, "rev-parse", "HEAD")

    receipt_path = tmp_path / "mutate_receipt.json"
    res = run_mutate(repo, CustosConfig(), suite="core", write_receipt=str(receipt_path))
    assert res.exit_code == EXIT_OK
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema_version"] == 1
    assert receipt["kind"] == "mutate"
    assert receipt["head_sha"] == head_sha
    assert receipt["status"] == "pass"
    assert receipt["exit_code"] == EXIT_OK
