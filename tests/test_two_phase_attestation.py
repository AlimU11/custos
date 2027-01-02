"""Regression and contract tests for v0.5.0 Wave 3 two-phase attestation and Q12 isolation."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from custos.cli import main as cli_main
from custos.config import load_config
from custos.gate import run_accept, run_dual_run, run_explain, run_plan, run_verify

if TYPE_CHECKING:
    import pytest


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp_path: Path, *, key_env: str | None = None) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test Author")
    _git(repo, "config", "user.email", "author@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    extra_key = f'attestation_key_env = "{key_env}"\n' if key_env else ""
    (repo / "pyproject.toml").write_text(
        "[project]\n"
        'name = "demo"\n'
        'version = "0.1.0"\n'
        'requires-python = ">=3.12"\n\n'
        "[tool.custos]\n"
        'runner = "pytest"\n'
        "openspec = true\n"
        f"{extra_key}\n"
        "[tool.custos.risk_floor]\n"
        '"README.md" = "R1"\n'
        '"src/**" = "R2"\n',
        encoding="utf-8",
    )
    (repo / "src").mkdir()
    (repo / "src" / "calc.py").write_text(
        "def double(x: int) -> int:\n    return x\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test_base.py").write_text(
        "def test_base() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _prepare_change(repo: Path, change: str) -> None:
    cdir = repo / "openspec" / "changes" / change
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "proposal.md").write_text(f"# Proposal: {change}\n", encoding="utf-8")


def test_attest_signs_unsigned_receipt_and_passes_accept(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unsigned receipt signed via ``custos attest`` passes ``accept --require-attestation``."""
    repo, base_sha = _init_repo(tmp_path)
    _prepare_change(repo, "demo")
    (repo / "tests" / "test_calc.py").write_text(
        "from src.calc import double\n\ndef test_double() -> None:\n    assert double(3) == 6\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "expectations")

    cfg = load_config(repo)
    plan_res = run_plan(repo, cfg, change="demo", base=base_sha)
    assert plan_res.exit_code == 0
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "plan")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "src" / "calc.py").write_text(
        "def double(x: int) -> int:\n    return x * 2\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "impl")

    monkeypatch.delenv("CUSTOS_ATTESTATION_KEY", raising=False)
    unsigned_path = tmp_path / "verify_unsigned.json"
    ver_res = run_verify(
        repo,
        cfg,
        change="demo",
        base=base_sha,
        frozen=plan_sha,
        stage="local",
        write_receipt=str(unsigned_path),
    )
    assert ver_res.exit_code == 0
    unsigned_doc = json.loads(unsigned_path.read_text(encoding="utf-8"))
    assert "attestation" not in unsigned_doc

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "ci-isolated-secret")
    monkeypatch.setenv("GITHUB_ACTOR", "ci-attester")

    blocked = run_accept(
        repo,
        cfg,
        change="demo",
        base=base_sha,
        frozen=plan_sha,
        receipt_paths=[str(unsigned_path)],
        require_attestation=True,
    )
    assert blocked.exit_code == 1
    assert any(e["code"] == "accept.attestation_missing" for e in blocked.errors)

    signed_path = tmp_path / "verify_signed.json"
    rc = cli_main(
        [
            "attest",
            str(unsigned_path),
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--output",
            str(signed_path),
        ]
    )
    assert rc == 0
    attest_out = json.loads(capsys.readouterr().out)
    assert attest_out["status"] == "pass"
    assert attest_out["data"]["trust_boundary"] == "isolated_attestation"

    signed_doc = json.loads(signed_path.read_text(encoding="utf-8"))
    assert signed_doc["provenance"]["trust_boundary"] == "isolated_attestation"
    assert signed_doc["provenance"]["actor"] == "ci-attester"
    assert signed_doc["attestation"]["scheme"] == "hmac-sha256"

    acc = run_accept(
        repo,
        cfg,
        change="demo",
        base=base_sha,
        frozen=plan_sha,
        receipt_paths=[str(signed_path)],
        require_attestation=True,
    )
    assert acc.exit_code == 0
    assert acc.data["accepted"] is True
    assert acc.data["trust_chain"]["plan_sha"] == plan_sha
    assert acc.data["trust_chain"]["trust_boundaries"] == ["isolated_attestation"]

    exp_rc = cli_main(
        [
            "explain",
            "demo",
            "--repo",
            str(repo),
            "--base",
            base_sha,
            "--frozen",
            plan_sha,
            "--receipt",
            str(signed_path),
            "--require-attestation",
            "--format",
            "text",
        ]
    )
    assert exp_rc == 0
    exp_text = capsys.readouterr().out
    assert "Trust chain:" in exp_text
    assert "isolated_attestation" in exp_text


def test_attest_rejects_sha_mismatch_invalid_schema_and_missing_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``custos attest`` rejects missing keys (exit 2), SHA mismatches (exit 1), and bad schemas."""
    repo, base_sha = _init_repo(tmp_path)
    head_sha = _git(repo, "rev-parse", "HEAD")

    receipt = tmp_path / "rcpt.json"
    receipt.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "base_sha": base_sha,
                "head_sha": head_sha,
                "stage": "local",
                "effective_tier": "R1",
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.delenv("CUSTOS_ATTESTATION_KEY", raising=False)
    rc_missing = cli_main(["attest", str(receipt), "--repo", str(repo), "--base", base_sha])
    assert rc_missing == 2
    out_missing = json.loads(capsys.readouterr().out)
    assert any(e["code"] == "attest.key_missing" for e in out_missing["errors"])

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "secret-key")
    bad_sha = tmp_path / "bad_sha.json"
    bad_sha.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "base_sha": base_sha,
                "head_sha": "0" * 40,
                "stage": "local",
                "effective_tier": "R1",
                "status": "pass",
                "exit_code": 0,
            }
        ),
        encoding="utf-8",
    )
    rc_sha = cli_main(["attest", str(bad_sha), "--repo", str(repo), "--base", base_sha])
    assert rc_sha == 1
    out_sha = json.loads(capsys.readouterr().out)
    assert any(e["code"] == "attest.sha_mismatch" for e in out_sha["errors"])

    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "kind": "verify",
                "base_sha": base_sha,
                "head_sha": head_sha,
                "stage": "local",
                "effective_tier": "R1",
                "status": "pass",
                "exit_code": 0,
                "unexpected_typo": True,
            }
        ),
        encoding="utf-8",
    )
    rc_schema = cli_main(["attest", str(bad_schema), "--repo", str(repo), "--base", base_sha])
    assert rc_schema == 1
    out_schema = json.loads(capsys.readouterr().out)
    assert any(e["code"] == "schema.unknown_key" for e in out_schema["errors"])


def test_inline_signing_records_inline_trust_boundary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inline-signed receipts record ``provenance.trust_boundary == 'inline'``."""
    repo, base_sha = _init_repo(tmp_path)
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "readme")

    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "inline-secret")
    cfg = load_config(repo)
    rcpt_path = tmp_path / "inline.json"
    ver = run_verify(
        repo,
        cfg,
        base=base_sha,
        stage="local",
        write_receipt=str(rcpt_path),
    )
    assert ver.exit_code == 0
    doc = json.loads(rcpt_path.read_text(encoding="utf-8"))
    assert doc["provenance"]["trust_boundary"] == "inline"

    exp = run_explain(
        repo,
        cfg,
        base=base_sha,
        receipt_paths=[str(rcpt_path)],
        require_attestation=True,
    )
    assert exp.exit_code == 0
    assert exp.data["trust_chain"]["trust_boundaries"] == ["inline"]


def test_plan_strips_custom_attestation_key_in_collect_and_red_phase(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Q12a/Q12b: ``plan --freeze-instances --verify-red`` strips custom ``attestation_key_env``."""
    repo, base_sha = _init_repo(tmp_path, key_env="CUSTOM_SIGNING_SECRET")
    _prepare_change(repo, "q12-plan")
    (repo / "tests" / "test_q12.py").write_text(
        "import os\n"
        "from src.calc import double\n\n"
        'assert "CUSTOM_SIGNING_SECRET" not in os.environ, "key leaked during collection"\n\n'
        "def test_q12_red() -> None:\n"
        '    if "CUSTOM_SIGNING_SECRET" in os.environ:\n'
        '        raise RuntimeError("key leaked during RED phase")\n'
        "    assert double(3) == 6\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "q12 expectations")

    monkeypatch.setenv("CUSTOM_SIGNING_SECRET", "super-secret-value")
    cfg = load_config(repo)
    res = run_plan(
        repo,
        cfg,
        change="q12-plan",
        base=base_sha,
        freeze_instances=True,
        verify_red=True,
        change_type="bugfix",
    )
    assert res.exit_code == 0, res.errors
    assert res.data["frozen_instance_count"] == 1


def test_dual_run_strips_custom_attestation_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Q12c: ``dual-run`` strips custom ``attestation_key_env`` in version probe and scenarios."""
    repo, base_sha = _init_repo(tmp_path, key_env="CUSTOM_DUAL_KEY")
    fake_cli = tmp_path / "fake_cli.py"
    fake_cli.write_text(
        "import json, os, sys\n"
        'if "CUSTOM_DUAL_KEY" in os.environ or "CUSTOS_ATTESTATION_KEY" in os.environ:\n'
        '    sys.stderr.write("KEY_LEAKED\\n")\n'
        "    raise SystemExit(99)\n"
        'if "--version" in sys.argv:\n'
        '    print("custos 0.4.1")\n'
        "    raise SystemExit(0)\n"
        'print(json.dumps({"status": "pass", "errors": []}))\n',
        encoding="utf-8",
    )

    monkeypatch.setenv("CUSTOM_DUAL_KEY", "dual-secret")
    monkeypatch.setenv("CUSTOS_ATTESTATION_KEY", "default-secret")
    cfg = load_config(repo)
    cmd = f'"{sys.executable}" "{fake_cli}"'
    res = run_dual_run(
        repo,
        cfg,
        base=base_sha,
        trusted_cmd=cmd,
        candidate_cmd=cmd,
        scenarios=("doctor",),
    )
    assert res.exit_code == 0, res.errors
    assert res.data["trusted_version"] == "0.4.1"
    assert res.data["candidate_version"] == "0.4.1"


def test_all_non_git_subprocess_calls_pass_explicit_env() -> None:
    """Q12d: Every non-Git ``subprocess.run`` in ``src/custos`` passes explicit ``env=``."""
    src_root = Path(__file__).resolve().parents[1] / "src" / "custos"
    missing_env: list[str] = []
    for py_file in sorted(src_root.rglob("*.py")):
        rel = py_file.relative_to(src_root).as_posix()
        if rel == "_git.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
            ):
                continue
            # Allow `git archive` invocation in planning.py.
            if (
                node.args
                and isinstance(node.args[0], ast.List)
                and node.args[0].elts
                and isinstance(node.args[0].elts[0], ast.Constant)
                and node.args[0].elts[0].value == "git"
            ):
                continue
            kw_names = {kw.arg for kw in node.keywords}
            if "env" not in kw_names:
                missing_env.append(f"{rel}:{node.lineno}")
    assert not missing_env, f"subprocess.run calls missing explicit env=: {missing_env}"
