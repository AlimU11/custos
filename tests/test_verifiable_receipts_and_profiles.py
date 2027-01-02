"""Independent frozen tests for v0.4 Wave 2: verifiable receipts and executable profiles."""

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


def _init_repo(
    tmp_path: Path,
    *,
    change: str = "demo-v04-w2",
    author_name: str = "Author One",
    author_email: str = "author@example.com",
    extra_pyproject: str = "",
) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", author_name)
    _git(repo, "config", "user.email", author_email)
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
{extra_pyproject}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (repo / "openspec" / "changes" / change).mkdir(parents=True)
    (repo / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text(
        "def double(x: int) -> int:\n    return x * 2\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "from src.app import double\n\ndef test_double() -> None:\n    assert double(3) == 6\n",
        encoding="utf-8",
    )
    (repo / "README.md").write_text(
        "# Demo\n\n```python\nassert 1 + 1 == 2\n```\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def _setup_r2_plan_and_impl(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    change: str = "demo-v04-w2",
    profile: str = "pure",
) -> tuple[str, str, str]:
    base_sha = _git(repo, "rev-parse", "HEAD")
    (repo / "tests" / "test_app.py").write_text(
        "from src.app import double\n\n"
        "def test_double() -> None:\n    assert double(3) == 6\n\n"
        "def test_double_zero() -> None:\n    assert double(0) == 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations")

    rc, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            change,
            "--base",
            base_sha,
            "--profile",
            profile,
        ],
    )
    assert rc == EXIT_OK
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "app.py").write_text(
        "def double(x: int) -> int:\n    return x + x\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "impl")
    head_sha = _git(repo, "rev-parse", "HEAD")
    return base_sha, plan_sha, head_sha


def test_signed_receipt_passes_accept_and_records_provenance(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Signed verify receipt records provenance and passes accept --require-attestation."""
    repo = _init_repo(tmp_path)
    base_sha, plan_sha, _head_sha = _setup_r2_plan_and_impl(repo, capsys)

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "test-secret-v04")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_RUN_ID", "987654")

    receipt_path = tmp_path / "verify.json"
    rc_v, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(receipt_path),
        ],
    )
    assert rc_v == EXIT_OK

    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["provenance"]["producer"] == "ci"
    assert receipt["provenance"]["ci_run_id"] == "987654"
    assert receipt["provenance"]["profile"] == "pure"
    assert isinstance(receipt["provenance"]["custos_version"], str)
    assert receipt["attestation"]["scheme"] == "hmac-sha256"
    assert receipt["attestation"]["key_env"] == "CUSTOS_ATTESTATION_KEY"
    assert len(receipt["attestation"]["digest"]) == 64

    rc_a, out_a = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(receipt_path),
            "--require-attestation",
        ],
    )
    assert rc_a == EXIT_OK
    assert out_a["data"]["accepted"] is True


def test_tampered_signed_receipt_rejected_by_accept(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Modifying a signed receipt after creation fails accept with accept.attestation_invalid."""
    repo = _init_repo(tmp_path)
    base_sha, plan_sha, _head_sha = _setup_r2_plan_and_impl(repo, capsys)

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "test-secret-v04")
    receipt_path = tmp_path / "verify.json"
    rc_v, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(receipt_path),
        ],
    )
    assert rc_v == EXIT_OK

    doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    doc["provenance"]["producer"] = "forged"
    receipt_path.write_text(json.dumps(doc), encoding="utf-8")

    rc_a, out_a = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(receipt_path),
            "--require-attestation",
        ],
    )
    assert rc_a == EXIT_FAIL
    assert out_a["data"]["accepted"] is False
    codes = {e["code"] for e in out_a["errors"]}
    assert "accept.attestation_invalid" in codes


def test_unsigned_receipt_and_missing_key_rejected_when_attestation_required(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing key exits 2; unsigned receipt exits 1 when --require-attestation is active."""
    repo = _init_repo(tmp_path)
    base_sha, plan_sha, _head_sha = _setup_r2_plan_and_impl(repo, capsys)

    monkeypatch.delenv("CUSTOS_ATTESTATION_KEY", raising=False)
    receipt_path = tmp_path / "verify.json"
    rc_v, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(receipt_path),
        ],
    )
    assert rc_v == EXIT_OK
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert "attestation" not in receipt

    rc_missing_key, out_missing_key = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(receipt_path),
            "--require-attestation",
        ],
    )
    assert rc_missing_key == EXIT_ERROR
    assert {e["code"] for e in out_missing_key["errors"]} == {"accept.attestation_key_missing"}

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "test-secret-v04")
    rc_unsigned, out_unsigned = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(receipt_path),
            "--require-attestation",
        ],
    )
    assert rc_unsigned == EXIT_FAIL
    assert out_unsigned["data"]["accepted"] is False
    assert "accept.attestation_missing" in {e["code"] for e in out_unsigned["errors"]}


def test_custom_attestation_key_env_and_mutate_receipt_signing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Custom --attestation-key-env signs mutate and verify receipts verified by accept."""
    repo = _init_repo(tmp_path)
    (repo / "custos.mutations.yaml").write_text(
        yaml.safe_dump(
            {
                "suites": {
                    "core": [
                        {
                            "name": "double_check",
                            "expected_healthy": 6,
                            "expected_fault": 5,
                            "baseline_cmd": [sys.executable, "-c", "print(6)"],
                            "mutated_cmd": [sys.executable, "-c", "print(5)"],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add mutations")

    base_sha, plan_sha, _head_sha = _setup_r2_plan_and_impl(repo, capsys)
    monkeypatch.setenv("MY_CUSTOM_KEY", "custom-secret-key")

    verify_rcpt = tmp_path / "verify.json"
    mutate_rcpt = tmp_path / "mutate.json"

    rc_v, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(verify_rcpt),
            "--attestation-key-env",
            "MY_CUSTOM_KEY",
        ],
    )
    assert rc_v == EXIT_OK

    rc_m, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "mutate",
            "--base",
            base_sha,
            "--write-receipt",
            str(mutate_rcpt),
            "--attestation-key-env",
            "MY_CUSTOM_KEY",
        ],
    )
    assert rc_m == EXIT_OK
    m_doc = json.loads(mutate_rcpt.read_text(encoding="utf-8"))
    assert m_doc["attestation"]["key_env"] == "MY_CUSTOM_KEY"
    assert "provenance" in m_doc

    rc_a, out_a = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(verify_rcpt),
            "--receipt",
            str(mutate_rcpt),
            "--require-attestation",
            "--attestation-key-env",
            "MY_CUSTOM_KEY",
        ],
    )
    assert rc_a == EXIT_OK
    assert out_a["data"]["accepted"] is True


def test_reviewer_independence_rejects_self_approval_and_missing_reviewer_id(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Enforcing reviewer independence rejects missing reviewer_id and commit author matches."""
    repo = _init_repo(
        tmp_path,
        author_name="Author One",
        author_email="author@example.com",
    )
    base_sha, plan_sha, head_sha = _setup_r2_plan_and_impl(repo, capsys)

    review_path = tmp_path / "review.json"

    # 1. Missing reviewer_id
    review_path.write_text(
        json.dumps({"base_sha": base_sha, "reviewed_sha": head_sha, "verdict": "pass"}),
        encoding="utf-8",
    )
    rc_miss, out_miss = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--tier",
            "R3",
            "--review",
            str(review_path),
            "--enforce-independent-review",
        ],
    )
    assert rc_miss == EXIT_FAIL
    assert "review.reviewer_missing" in {e["code"] for e in out_miss["errors"]}

    # 2. Self-approval by email
    review_path.write_text(
        json.dumps(
            {
                "base_sha": base_sha,
                "reviewed_sha": head_sha,
                "verdict": "pass",
                "reviewer_id": "author@example.com",
            }
        ),
        encoding="utf-8",
    )
    rc_self, out_self = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--tier",
            "R3",
            "--review",
            str(review_path),
            "--enforce-independent-review",
        ],
    )
    assert rc_self == EXIT_FAIL
    assert "review.self_approval_forbidden" in {e["code"] for e in out_self["errors"]}

    # 3. Independent reviewer passes
    review_path.write_text(
        json.dumps(
            {
                "base_sha": base_sha,
                "reviewed_sha": head_sha,
                "verdict": "pass",
                "reviewer_id": "independent@example.com",
            }
        ),
        encoding="utf-8",
    )
    rc_ok, out_ok = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--tier",
            "R3",
            "--review",
            str(review_path),
            "--enforce-independent-review",
        ],
    )
    assert rc_ok == EXIT_OK
    assert out_ok["data"]["checks"]["review"] == "pass"


def test_hygiene_write_receipt_and_executable_profile_obligations_in_accept(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Profile obligations require matching hygiene/verify receipts in custos accept."""
    repo = _init_repo(
        tmp_path,
        extra_pyproject='\n[tool.custos.hygiene]\ndocs_examples = ["README.md"]\n',
    )
    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "docs_guarded.yaml").write_text(
        yaml.safe_dump(
            {
                "extends": "pure",
                "default_tier": "R2",
                "obligations": [
                    {"id": "core_tests", "evidence": "test"},
                    {"id": "doc_examples", "evidence": "examples"},
                ],
            }
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add custom profile")

    base_sha, plan_sha, head_sha = _setup_r2_plan_and_impl(
        repo,
        capsys,
        profile="docs_guarded",
    )

    verify_rcpt = tmp_path / "verify.json"
    rc_v, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(verify_rcpt),
        ],
    )
    assert rc_v == EXIT_OK

    # Without hygiene receipt, profile:doc_examples (examples) blocks accept
    rc_fail, out_fail = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(verify_rcpt),
        ],
    )
    assert rc_fail == EXIT_FAIL
    assert out_fail["data"]["accepted"] is False
    assert "profile:doc_examples (examples)" in out_fail["data"]["missing_obligations"]

    # Produce hygiene receipt with --examples
    hygiene_rcpt = tmp_path / "hygiene.json"
    rc_h, _ = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "hygiene",
            "--examples",
            "--base",
            base_sha,
            "--write-receipt",
            str(hygiene_rcpt),
        ],
    )
    assert rc_h == EXIT_OK
    h_doc = json.loads(hygiene_rcpt.read_text(encoding="utf-8"))
    assert h_doc["kind"] == "hygiene"
    assert h_doc["head_sha"] == head_sha
    assert h_doc["base_sha"] == base_sha
    assert h_doc["checks"]["examples"] == "pass"
    assert "provenance" in h_doc

    # With both verify and hygiene receipts, accept passes
    rc_pass, out_pass = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(verify_rcpt),
            "--receipt",
            str(hygiene_rcpt),
        ],
    )
    assert rc_pass == EXIT_OK
    assert out_pass["data"]["accepted"] is True
    assert out_pass["data"]["missing_obligations"] == []


def test_tampering_profile_obligations_after_plan_still_enforced_from_git(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Removing profile obligations from acceptance.yaml after PLAN still blocks accept."""
    repo = _init_repo(
        tmp_path,
        extra_pyproject='\n[tool.custos.hygiene]\ndocs_examples = ["README.md"]\n',
    )
    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "docs_guarded.yaml").write_text(
        yaml.safe_dump(
            {
                "extends": "pure",
                "default_tier": "R2",
                "obligations": [
                    {"id": "doc_examples", "evidence": "examples"},
                ],
            }
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add custom profile")

    base_sha, plan_sha, _head_sha = _setup_r2_plan_and_impl(
        repo,
        capsys,
        profile="docs_guarded",
    )

    # Tamper with acceptance.yaml in working tree and commit
    acc_path = repo / "openspec" / "changes" / "demo-v04-w2" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    acc_doc["obligations"] = []
    acc_path.write_text(yaml.safe_dump(acc_doc, sort_keys=False), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "tamper obligations")

    verify_rcpt = tmp_path / "verify.json"
    _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "verify",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--write-receipt",
            str(verify_rcpt),
        ],
    )

    rc_a, out_a = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "accept",
            "demo-v04-w2",
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(verify_rcpt),
        ],
    )
    assert rc_a == EXIT_FAIL
    assert out_a["data"]["accepted"] is False
    codes = {e["code"] for e in out_a["errors"]}
    assert "plan.acceptance_tampered" in codes
    assert "accept.missing_obligation" in codes
    assert "profile:doc_examples (examples)" in out_a["data"]["missing_obligations"]
