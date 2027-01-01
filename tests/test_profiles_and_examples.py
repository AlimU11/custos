"""Independent frozen tests for Wave 3: extensible profiles and pluggable example handlers."""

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


def _init_repo(tmp_path: Path, *, change: str = "demo-v3") -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")

    (repo / "pyproject.toml").write_text(
        """
[tool.custos]
runner = "pytest"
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
    (repo / "src" / "app.py").write_text("X = 1\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_base.py").write_text(
        "def test_base() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "tests" / "test_metric.py").write_text(
        "def test_metric_empty() -> None:\n    assert 0 == 0\n",
        encoding="utf-8",
    )
    _git(repo, "add", "tests/test_metric.py")
    _git(repo, "commit", "-m", "plan tests")
    plan_sha = _git(repo, "rev-parse", "HEAD")
    return repo, base_sha, plan_sha


def test_custom_profile_extends_builtin_monotonically(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, base_sha, _ = _init_repo(tmp_path)
    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "metric.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 2,
                "profile": "metric",
                "extends": "pure",
                "default_tier": "R3",
                "obligations": [
                    {"id": "independent_reference", "evidence": "test"},
                    {"id": "backend_equivalence", "evidence": "matrix"},
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add metric profile")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v3",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--profile",
            "metric",
        ],
    )
    assert code == EXIT_OK, payload
    assert payload["data"]["effective_tier"] == "R3"

    acc_path = repo / "openspec" / "changes" / "demo-v3" / "acceptance.yaml"
    acc_doc = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
    assert acc_doc["profile"] == "metric"
    assert acc_doc["risk_tier"] == "R3"
    assert "deterministic_outputs" in acc_doc["checks"]
    assert "boundary_inputs" in acc_doc["checks"]
    obligation_ids = [o["id"] for o in acc_doc.get("obligations", [])]
    assert "independent_reference" in obligation_ids
    assert "backend_equivalence" in obligation_ids


def test_profile_inheritance_cycle_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, base_sha, _ = _init_repo(tmp_path)
    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "alpha.yaml").write_text(
        yaml.safe_dump({"profile": "alpha", "extends": "beta"}, sort_keys=False),
        encoding="utf-8",
    )
    (profiles_dir / "beta.yaml").write_text(
        yaml.safe_dump({"profile": "beta", "extends": "alpha"}, sort_keys=False),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add cyclic profiles")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    code, payload = _run_cli(
        capsys,
        [
            "--repo",
            str(repo),
            "plan",
            "demo-v3",
            "--base",
            base_sha,
            "--head",
            plan_sha,
            "--profile",
            "alpha",
        ],
    )
    assert code == EXIT_FAIL
    codes = [err.get("code") for err in payload["errors"]]
    assert "profile.cycle_detected" in codes


def test_profile_downgrade_tier_or_drop_obligations_rejected(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, base_sha, _ = _init_repo(tmp_path)
    profiles_dir = repo / ".custos" / "profiles"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "weak_tier.yaml").write_text(
        yaml.safe_dump(
            {"profile": "weak_tier", "extends": "storage", "default_tier": "R1"},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (profiles_dir / "drop_obs.yaml").write_text(
        yaml.safe_dump(
            {
                "profile": "drop_obs",
                "extends": "pure",
                "drop_obligations": ["deterministic_outputs"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add downgrading profiles")
    plan_sha = _git(repo, "rev-parse", "HEAD")

    for prof in ("weak_tier", "drop_obs"):
        code, payload = _run_cli(
            capsys,
            [
                "--repo",
                str(repo),
                "plan",
                "demo-v3",
                "--base",
                base_sha,
                "--head",
                plan_sha,
                "--profile",
                prof,
            ],
        )
        assert code == EXIT_FAIL, payload
        codes = [err.get("code") for err in payload["errors"]]
        assert "profile.downgrade_forbidden" in codes


def test_custom_yaml_example_handler_all_modes_and_fragment_skip(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    log_path = tmp_path / "invocations.jsonl"
    handler_script = repo / "verify_yaml.py"
    handler_script.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "mode = sys.argv[1]\n"
        "example_file = Path(sys.argv[2])\n"
        "source_file = sys.argv[3]\n"
        "block_index = sys.argv[4]\n"
        f"log = Path({str(log_path)!r})\n"
        "with log.open('a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps({\n"
        "        'mode': mode,\n"
        "        'source': source_file,\n"
        "        'index': int(block_index),\n"
        "        'body': example_file.read_text(encoding='utf-8').strip(),\n"
        "    }) + '\\n')\n",
        encoding="utf-8",
    )
    (repo / "GUIDE.md").write_text(
        "# Guide\n\n"
        "```yaml\n"
        "kind: default_validate\n"
        "```\n\n"
        "```yaml custos:mode=compile\n"
        "kind: compile_case\n"
        "```\n\n"
        "```yaml custos:mode=execute\n"
        "kind: execute_case\n"
        "```\n\n"
        "```yaml custos:mode=expect_error\n"
        "kind: error_case\n"
        "```\n\n"
        "```yaml custos:mode=fragment\n"
        "incomplete: true\n"
        "```\n",
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text(
        f"""
[tool.custos]
runner_python = {sys.executable!r}

[tool.custos.hygiene]
docs_examples = ["GUIDE.md"]

[[tool.custos.hygiene.example_handlers]]
language = "yaml"
command = [
  "{{python}}",
  "verify_yaml.py",
  "{{mode}}",
  "{{example}}",
  "{{source_file}}",
  "{{block_index}}",
]
modes = ["validate", "compile", "execute", "expect_error"]
default_mode = "validate"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    code, payload = _run_cli(capsys, ["--repo", str(repo), "hygiene", "--examples"])
    assert code == EXIT_OK, payload
    assert payload["data"]["checks"]["examples"] == "pass"

    records = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert [r["mode"] for r in records] == ["validate", "compile", "execute", "expect_error"]


def test_failing_custom_example_handler_reports_block_details(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "fail_yaml.py").write_text(
        "import sys\n"
        "if sys.argv[1] == 'execute':\n"
        "    print('boom on execute', file=sys.stderr)\n"
        "    raise SystemExit(1)\n",
        encoding="utf-8",
    )
    (repo / "GUIDE.md").write_text(
        "# Guide\n\n"
        "```yaml custos:mode=validate\n"
        "ok: true\n"
        "```\n\n"
        "```yaml custos:mode=execute\n"
        "bad: true\n"
        "```\n",
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text(
        f"""
[tool.custos]
runner_python = {sys.executable!r}

[tool.custos.hygiene]
docs_examples = ["GUIDE.md"]

[[tool.custos.hygiene.example_handlers]]
language = "yaml"
command = ["{{python}}", "fail_yaml.py", "{{mode}}", "{{example}}"]
modes = ["validate", "execute"]
default_mode = "validate"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    code, payload = _run_cli(capsys, ["--repo", str(repo), "hygiene", "--examples"])
    assert code == EXIT_FAIL
    matching = [
        err for err in payload["errors"] if err.get("code") == "hygiene.docs_example_failed"
    ]
    assert matching
    assert matching[0]["path"] == "GUIDE.md"
    assert matching[0]["language"] == "yaml"
    assert matching[0]["mode"] == "execute"
    assert matching[0]["block_index"] == 2


def test_builtin_python_examples_still_work_without_handlers(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text(
        "# Demo\n\n```python\nassert 2 + 2 == 4\n```\n",
        encoding="utf-8",
    )
    (repo / "pyproject.toml").write_text(
        '[tool.custos.hygiene]\ndocs_examples = ["README.md"]\n',
        encoding="utf-8",
    )

    code, payload = _run_cli(capsys, ["--repo", str(repo), "hygiene", "--examples"])
    assert code == EXIT_OK, payload
    assert payload["data"]["checks"]["examples"] == "pass"
