"""Golden positive and negative contract schema validation tests (v0.5.0 Wave 2)."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

import yaml

from custos.cli import main
from custos.config import load_config
from custos.gate import run_plan

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_validate_golden_valid_documents_for_all_five_formats(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """All five valid public contract formats pass custos validate with auto-detection."""
    acc_file = tmp_path / "acceptance.yaml"
    acc_file.write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "change": "demo",
                "profile": "pure",
                "risk_tier": "R2",
                "base_sha": "a" * 40,
                "expectations_sha": "b" * 40,
                "frozen_tests": {"tests/test_a.py": {"test_ok": {}}},
                "obligations": [{"id": "core", "evidence": "test"}],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    prof_file = tmp_path / "metric.yaml"
    prof_file.write_text(
        yaml.safe_dump(
            {
                "profile": "metric",
                "extends": "pure",
                "default_tier": "R3",
                "obligations": [{"id": "backend_matrix", "evidence": "matrix"}],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    review_file = tmp_path / "review.json"
    review_file.write_text(
        json.dumps(
            {
                "verdict": "approve",
                "base_sha": "a" * 40,
                "head_sha": "b" * 40,
                "reviewer_id": "reviewer@example.com",
            }
        ),
        encoding="utf-8",
    )

    receipt_file = tmp_path / "verify_receipt.json"
    receipt_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "stage": "local",
                "base_sha": "a" * 40,
                "head_sha": "b" * 40,
                "effective_tier": "R2",
                "status": "pass",
                "exit_code": 0,
                "checks": {"local": {"passed": True}},
                "provenance": {"custos_version": "0.5.0", "producer": "local"},
            }
        ),
        encoding="utf-8",
    )

    scenarios_file = tmp_path / "scenarios.yaml"
    scenarios_file.write_text(
        yaml.safe_dump(
            {
                "scenarios": [
                    {
                        "id": "doctor-ok",
                        "command": "doctor",
                        "expected": {"exit_code": 0, "error_codes": []},
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    expected_kinds = [
        (acc_file, "acceptance"),
        (prof_file, "profile"),
        (review_file, "review"),
        (receipt_file, "receipt"),
        (scenarios_file, "scenarios"),
    ]
    for path, expected_kind in expected_kinds:
        rc = main(["validate", str(path)])
        out = json.loads(capsys.readouterr().out)
        assert rc == 0, f"{expected_kind}: {out}"
        assert out["data"]["valid"] is True
        assert out["data"]["kind"] == expected_kind


def test_validate_rejects_unknown_keys_in_acceptance_and_profile(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Misspelled top-level keys in acceptance.yaml and profiles fail with schema.unknown_key."""
    acc_file = tmp_path / "bad_acceptance.yaml"
    acc_file.write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "profile": "pure",
                "obligatons": [{"id": "core", "evidence": "test"}],
            }
        ),
        encoding="utf-8",
    )
    rc1 = main(["validate", str(acc_file), "--kind", "acceptance"])
    out1 = json.loads(capsys.readouterr().out)
    assert rc1 == 1
    assert out1["data"]["valid"] is False
    assert any(e["code"] == "schema.unknown_key" for e in out1["errors"]), out1["errors"]

    prof_file = tmp_path / "bad_profile.yaml"
    prof_file.write_text(
        yaml.safe_dump(
            {
                "profile": "custom",
                "extends": "pure",
                "unknwon_field": True,
            }
        ),
        encoding="utf-8",
    )
    rc2 = main(["validate", str(prof_file), "--kind", "profile"])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1
    assert any(e["code"] == "schema.unknown_key" for e in out2["errors"]), out2["errors"]


def test_validate_rejects_invalid_review_receipt_and_scenarios(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Invalid types, missing fields, and unknown keys fail for review, receipt, and scenarios."""
    bad_review = tmp_path / "bad_review.json"
    bad_review.write_text(
        json.dumps({"verdict": "maybe", "base_sha": "a" * 40, "extra_key": 1}),
        encoding="utf-8",
    )
    rc_rev = main(["validate", str(bad_review), "--kind", "review"])
    out_rev = json.loads(capsys.readouterr().out)
    assert rc_rev == 1
    codes_rev = {e["code"] for e in out_rev["errors"]}
    assert "schema.invalid_value" in codes_rev
    assert "schema.missing_field" in codes_rev
    assert "schema.unknown_key" in codes_rev

    bad_receipt = tmp_path / "bad_receipt.json"
    bad_receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "head_sha": "b" * 40,
                "status": "pass",
                "exit_code": True,
                "bogus": 123,
            }
        ),
        encoding="utf-8",
    )
    rc_rcpt = main(["validate", str(bad_receipt), "--kind", "receipt"])
    out_rcpt = json.loads(capsys.readouterr().out)
    assert rc_rcpt == 1
    codes_rcpt = {e["code"] for e in out_rcpt["errors"]}
    assert "schema.invalid_type" in codes_rcpt
    assert "schema.unknown_key" in codes_rcpt

    bad_scen = tmp_path / "bad_scenarios.yaml"
    bad_scen.write_text(
        yaml.safe_dump(
            {
                "scenarios": [
                    {
                        "id": "s1",
                        "command": "doctor",
                        "expected": {"exit_code": 0, "typo_key": True},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    rc_sc = main(["validate", str(bad_scen), "--kind", "scenarios"])
    out_sc = json.loads(capsys.readouterr().out)
    assert rc_sc == 1
    assert any(e["code"] == "schema.unknown_key" for e in out_sc["errors"]), out_sc["errors"]


def test_validate_missing_or_unparseable_file_returns_tool_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing file or broken YAML/JSON syntax exits with code 2."""
    rc_missing = main(["validate", str(tmp_path / "nope.yaml")])
    out_missing = json.loads(capsys.readouterr().out)
    assert rc_missing == 2
    assert any(e["code"] == "schema.file_missing" for e in out_missing["errors"])

    broken = tmp_path / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    rc_broken = main(["validate", str(broken), "--kind", "review"])
    out_broken = json.loads(capsys.readouterr().out)
    assert rc_broken == 2
    assert any(e["code"] == "schema.parse_error" for e in out_broken["errors"])


def test_custom_profile_unknown_key_fails_fast_at_plan(tmp_path: Path) -> None:
    """Unknown top-level keys in .custos/profiles/*.yaml fail fast during custos plan."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "a@b.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "A"], cwd=repo, check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=repo, check=True)

    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.1.0"\n\n'
        '[tool.custos]\nrunner = "pytest"\nopenspec = false\n'
        'profiles_dir = ".custos/profiles"\n',
        encoding="utf-8",
    )
    prof_dir = repo / ".custos" / "profiles"
    prof_dir.mkdir(parents=True)
    (prof_dir / "typo.yaml").write_text(
        "profile: typo\nextends: pure\nobligatons: []\n",
        encoding="utf-8",
    )
    (repo / "openspec" / "changes" / "c1").mkdir(parents=True)
    (repo / "openspec" / "changes" / "c1" / "proposal.md").write_text("# c1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "base"], cwd=repo, check=True, capture_output=True)
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()

    cfg = load_config(repo)
    res = run_plan(
        repo, cfg, change="c1", base=base_sha, profile="typo", runner_python=sys.executable
    )
    assert res.exit_code != 0
    assert any(e["code"] == "schema.unknown_key" for e in res.errors), res.errors
