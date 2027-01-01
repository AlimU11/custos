"""Command-line interface and deterministic output formatting for custos."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from custos.config import ConfigError, CustosConfig, RiskDowngradeError, load_config

EXIT_OK: int = 0
EXIT_FAIL: int = 1
EXIT_ERROR: int = 2


@dataclass(frozen=True)
class CommandResult:
    """Structured outcome returned by every ``custos`` CLI subcommand.

    Attributes
    ----------
    command : str
        Name of the invoked subcommand.
    status : str
        Execution status: ``"pass"``, ``"fail"``, or ``"error"``.
    exit_code : int
        Process exit code (``0`` = pass, ``1`` = policy failure, ``2`` = tool/input error).
    data : dict[str, Any]
        Command-specific structured payload.
    errors : tuple[dict[str, Any], ...]
        Machine-readable error objects describing failures or environment issues.
    """

    command: str
    status: str
    exit_code: int
    data: dict[str, Any]
    errors: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the command result into a plain JSON-compatible dictionary.

        Returns
        -------
        dict[str, Any]
            Dictionary containing ``command``, ``status``, ``exit_code``, ``data``, and ``errors``.
        """
        return {
            "command": self.command,
            "status": self.status,
            "exit_code": self.exit_code,
            "data": self.data,
            "errors": list(self.errors),
        }


class _CustosArgumentParser(argparse.ArgumentParser):
    """ArgumentParser subclass that raises an exception instead of writing to stderr."""

    def error(self, message: str) -> NoReturn:
        raise ValueError(message)


def format_result(result: CommandResult, fmt: str = "json") -> str:
    """Format a ``CommandResult`` as compact deterministic JSON or human-readable text.

    Parameters
    ----------
    result : CommandResult
        Structured command execution outcome.
    fmt : str, default="json"
        Output format: ``"json"`` or ``"text"``.

    Returns
    -------
    str
        Formatted string ready to print to stdout.
    """
    if fmt == "json":
        return json.dumps(result.to_dict(), sort_keys=True, separators=(",", ":"))

    lines = [f"[{result.status}] custos {result.command} (exit={result.exit_code})"]
    if result.data:
        lines.extend(f"  {key}: {result.data[key]}" for key in sorted(result.data))
    for err in result.errors:
        code = err.get("code", "error")
        msg = err.get("message", "")
        lines.append(f"  error[{code}]: {msg}")
    return "\n".join(lines)


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    """Attach shared ``--format`` and ``--repo`` flags to a parser."""
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("json", "text"),
        default=argparse.SUPPRESS,
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--repo",
        dest="repo",
        default=argparse.SUPPRESS,
        help="Path to the target Git repository (default: current directory).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``custos`` CLI argument parser.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser with all v0.1 subcommands registered.
    """
    parser = _CustosArgumentParser(
        prog="custos",
        description="Risk-tiered verification harness and role skill pack.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("json", "text"),
        default="json",
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--repo",
        dest="repo",
        default=".",
        help="Path to the target Git repository (default: current directory).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    p_doctor = subparsers.add_parser("doctor", help="Check repository, OpenSpec, and skill health.")
    _add_common_flags(p_doctor)
    p_doctor.add_argument("--skills-target", default=None, help="Override synced skills directory.")

    p_tier = subparsers.add_parser("tier", help="Compute path-floor risk tier for BASE..HEAD.")
    _add_common_flags(p_tier)
    p_tier.add_argument("--base", required=True, help="Base Git revision.")
    p_tier.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_tier.add_argument("--declared", default=None, help="Declared risk tier (R0-R4).")

    p_plan = subparsers.add_parser("plan", help="Freeze acceptance plan and test AST inventory.")
    _add_common_flags(p_plan)
    p_plan.add_argument("change", help="OpenSpec change name.")
    p_plan.add_argument("--base", required=True, help="Base Git revision.")
    p_plan.add_argument("--head", default="HEAD", help="Plan Git revision (default: HEAD).")
    p_plan.add_argument(
        "--profile",
        default="pure",
        choices=("pure", "io", "storage", "optimizer", "cli"),
        help="Acceptance profile template.",
    )
    p_plan.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")

    p_verify = subparsers.add_parser("verify", help="Run risk-tiered verification gate.")
    _add_common_flags(p_verify)
    p_verify.add_argument("change", nargs="?", default=None, help="Optional OpenSpec change name.")
    p_verify.add_argument("--base", required=True, help="Base Git revision.")
    p_verify.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_verify.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")
    p_verify.add_argument(
        "--stage",
        default="local",
        choices=("local", "stand"),
        help="Verification stage (default: local).",
    )
    p_verify.add_argument("--review", default=None, help="Path to SHA-bound review.json (R3+).")
    p_verify.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")

    p_archive = subparsers.add_parser("archive-check", help="Verify an archived OpenSpec change.")
    _add_common_flags(p_archive)
    p_archive.add_argument("archived", help="Archived change directory name or path.")
    p_archive.add_argument("--base", required=True, help="Base Git revision.")
    p_archive.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_archive.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")

    p_evidence = subparsers.add_parser("evidence", help="Run non-importing AST evidence review.")
    _add_common_flags(p_evidence)
    p_evidence.add_argument("--base", required=True, help="Base Git revision.")
    p_evidence.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")

    p_hygiene = subparsers.add_parser(
        "hygiene", help="Run docstring, leak, wheel, and docs checks."
    )
    _add_common_flags(p_hygiene)
    p_hygiene.add_argument("--docs", action="store_true", help="Run public NumPy docstring checks.")
    p_hygiene.add_argument("--leaks", action="store_true", help="Run forbidden-regex leak scan.")
    p_hygiene.add_argument("--wheel", action="store_true", help="Run isolated wheel import check.")
    p_hygiene.add_argument(
        "--examples", action="store_true", help="Run documentation code examples."
    )
    p_hygiene.add_argument(
        "--imports", action="store_true", help="Run optional tach boundary check."
    )

    p_mutate = subparsers.add_parser("mutate", help="Run 4-state semantic mutation oracle.")
    _add_common_flags(p_mutate)
    p_mutate.add_argument("--suite", default=None, help="Optional mutation suite name.")
    p_mutate.add_argument(
        "--config", dest="mutate_config", default=None, help="Path to mutation suite YAML."
    )

    p_skills = subparsers.add_parser("skills", help="Manage bundled role skill pack.")
    _add_common_flags(p_skills)
    skills_sub = p_skills.add_subparsers(dest="skills_action", required=True)
    p_sync = skills_sub.add_parser("sync", help="Sync bundled SKILL.md files to target directory.")
    _add_common_flags(p_sync)
    p_sync.add_argument("--target", default=None, help="Target skills directory.")
    p_status = skills_sub.add_parser("status", help="Inspect skill pack sync status and drift.")
    _add_common_flags(p_status)
    p_status.add_argument("--target", default=None, help="Target skills directory.")

    return parser


def _dispatch(args: argparse.Namespace, repo_root: Path, config: CustosConfig) -> CommandResult:
    """Dispatch a parsed CLI namespace to the matching module implementation."""
    cmd = args.command
    if cmd == "doctor":
        from custos.gate import run_doctor

        return run_doctor(repo_root, config, skills_target=args.skills_target)
    if cmd == "tier":
        from custos.gate import run_tier

        return run_tier(repo_root, config, base=args.base, head=args.head, declared=args.declared)
    if cmd == "plan":
        from custos.gate import run_plan

        return run_plan(
            repo_root,
            config,
            change=args.change,
            base=args.base,
            head=args.head,
            profile=args.profile,
            declared_tier=args.tier,
        )
    if cmd == "verify":
        from custos.gate import run_verify

        return run_verify(
            repo_root,
            config,
            change=args.change,
            base=args.base,
            head=args.head,
            frozen=args.frozen,
            stage=args.stage,
            review_path=args.review,
            declared_tier=args.tier,
        )
    if cmd == "archive-check":
        from custos.gate import run_archive_check

        return run_archive_check(
            repo_root,
            config,
            archived=args.archived,
            base=args.base,
            head=args.head,
            frozen=args.frozen,
        )
    if cmd == "evidence":
        from custos.evidence import run_evidence

        return run_evidence(repo_root, config, base=args.base, head=args.head)
    if cmd == "hygiene":
        from custos.hygiene import run_hygiene

        return run_hygiene(
            repo_root,
            config,
            docs=args.docs,
            leaks=args.leaks,
            wheel=args.wheel,
            examples=args.examples,
            imports=args.imports,
        )
    if cmd == "mutate":
        from custos.mutations import run_mutate

        return run_mutate(repo_root, config, suite=args.suite, config_path=args.mutate_config)
    if cmd == "skills":
        from custos.skills import run_skills_status, run_skills_sync

        target = args.target or config.skills_target
        if args.skills_action == "sync":
            return run_skills_sync(repo_root, target=target)
        return run_skills_status(repo_root, target=target)

    return CommandResult(
        command=str(cmd),
        status="error",
        exit_code=EXIT_ERROR,
        data={},
        errors=({"code": "cli.unknown_command", "message": f"Unknown command: {cmd}"},),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the ``custos`` CLI and return a deterministic exit code.

    Parameters
    ----------
    argv : Sequence[str] or None, default=None
        Optional argument list; defaults to ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    int
        Exit code: ``0`` on pass, ``1`` on policy/verification failure,
        ``2`` on argument, configuration, or environment error.
    """
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Detect desired format early so argument errors can honor --format text if provided.
    early_fmt = "text" if ("--format" in raw_argv and "text" in raw_argv) else "json"

    try:
        args = parser.parse_args(raw_argv)
    except ValueError as exc:
        result = CommandResult(
            command="cli",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "cli.invalid_arguments", "message": str(exc)},),
        )
        print(format_result(result, early_fmt))
        return EXIT_ERROR
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else EXIT_OK

    fmt = args.output_format
    repo_root = Path(args.repo).resolve()

    try:
        config = load_config(repo_root)
        result = _dispatch(args, repo_root, config)
    except ConfigError as exc:
        result = CommandResult(
            command=args.command,
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )
    except RiskDowngradeError as exc:
        result = CommandResult(
            command=args.command,
            status="fail",
            exit_code=EXIT_FAIL,
            data={"floor": exc.floor, "declared": exc.declared},
            errors=({"code": exc.code, "message": str(exc)},),
        )
    except ModuleNotFoundError as exc:
        result = CommandResult(
            command=args.command,
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "cli.not_implemented", "message": str(exc)},),
        )
    except Exception as exc:  # pragma: no cover - defensive fallback
        result = CommandResult(
            command=args.command,
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "cli.unexpected_error", "message": str(exc)},),
        )

    print(format_result(result, fmt))
    return result.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
