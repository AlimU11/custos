"""Independent tests for the custos CLI skeleton, formatting, and exit codes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from custos.cli import (
    EXIT_ERROR,
    EXIT_FAIL,
    EXIT_OK,
    CommandResult,
    build_parser,
    format_result,
    main,
)

if TYPE_CHECKING:
    import pytest


def test_format_result_json_is_compact_and_deterministic() -> None:
    res = CommandResult(
        command="tier",
        status="pass",
        exit_code=EXIT_OK,
        data={"z": 1, "a": 2},
    )
    rendered = format_result(res, "json")
    assert "\n" not in rendered
    assert ": " not in rendered
    parsed = json.loads(rendered)
    assert list(parsed.keys()) == sorted(parsed.keys())
    assert parsed["command"] == "tier"
    assert parsed["status"] == "pass"
    assert parsed["data"] == {"a": 2, "z": 1}


def test_format_result_text_includes_command_status_and_errors() -> None:
    res = CommandResult(
        command="verify",
        status="fail",
        exit_code=EXIT_FAIL,
        data={"effective_tier": "R3"},
        errors=({"code": "risk.downgrade_forbidden", "message": "cannot downgrade"},),
    )
    rendered = format_result(res, "text")
    assert "verify" in rendered
    assert "fail" in rendered
    assert "risk.downgrade_forbidden" in rendered


def test_parser_registers_all_v01_subcommands() -> None:
    parser = build_parser()
    for argv in [
        ["doctor"],
        ["tier", "--base", "HEAD"],
        ["plan", "my-change", "--base", "HEAD"],
        ["verify", "--base", "HEAD"],
        ["verify", "--base", "HEAD", "--stage", "all", "--write-receipt", "v.json"],
        ["accept", "--base", "HEAD", "--receipt", "r.json"],
        ["archive-check", "2027-01-01-my-change", "--base", "HEAD"],
        ["evidence", "--base", "HEAD"],
        ["hygiene", "--docs"],
        ["mutate", "--write-receipt", "m.json"],
        ["skills", "status"],
        ["skills", "sync", "--target", ".agents/skills"],
    ]:
        ns = parser.parse_args(argv)
        assert ns.command == argv[0]


def test_cli_invalid_arguments_return_exit_code_2_and_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["unknown-subcommand"])
    assert code == EXIT_ERROR
    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload["status"] == "error"
    assert payload["errors"][0]["code"] == "cli.invalid_arguments"


def test_cli_invalid_config_returns_exit_code_2_and_json(
    tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "pyproject.toml").write_text('[tool.custos]\nrunner = "bad"\n', encoding="utf-8")
    code = main(["doctor", "--repo", str(tmp_path)])
    assert code == EXIT_ERROR
    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload["status"] == "error"
    assert payload["errors"][0]["code"] == "config.invalid"


def test_accept_help_documents_dual_run_receipt_schema() -> None:
    parser = build_parser()
    subparsers_actions = [a for a in parser._actions if isinstance(a.choices, dict)]  # noqa: SLF001
    choices = subparsers_actions[0].choices
    assert isinstance(choices, dict)
    accept_parser = choices["accept"]
    help_text = accept_parser.format_help()
    assert "dual_run" in help_text
    assert "base_sha" in help_text
    assert "head_sha" in help_text
    assert "exit_code" in help_text
