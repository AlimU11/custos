"""Command-line interface and deterministic output formatting for custos."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from custos import __version__
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos.config import ConfigError, CustosConfig, RiskDowngradeError, load_config
from custos.evidence import run_evidence
from custos.gate import (
    format_explain_text,
    run_accept,
    run_archive_check,
    run_attest,
    run_doctor,
    run_dual_run,
    run_explain,
    run_init,
    run_plan,
    run_tier,
    run_validate,
    run_verify,
)
from custos.hygiene import run_hygiene
from custos.mutations import run_mutate
from custos.skills import run_skills_status, run_skills_sync

if TYPE_CHECKING:
    from collections.abc import Sequence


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
        "--version",
        action="version",
        version=f"custos {__version__}",
        help="Show the custos version and exit.",
    )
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
        "--version",
        action="version",
        version=f"custos {__version__}",
        help="Show the custos version and exit.",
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
        help="Built-in or project-local acceptance profile name.",
    )
    p_plan.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")
    p_plan.add_argument(
        "--allow-empty-reason",
        default=None,
        help="Explicit justification permitting an empty frozen test set at R2+.",
    )
    p_plan.add_argument(
        "--freeze-instances",
        action="store_true",
        help="Collect and freeze concrete parameterized pytest nodeids (schema_version: 2).",
    )
    p_plan.add_argument(
        "--freeze-dependencies",
        action="store_true",
        help="Freeze AST hashes of fixtures and local helpers referenced by frozen tests.",
    )
    p_plan.add_argument(
        "--verify-red",
        action="store_true",
        help="Run frozen tests against BASE to verify pre-implementation RED phase.",
    )
    p_plan.add_argument(
        "--change-type",
        choices=("bugfix", "feature", "refactor"),
        default="bugfix",
        help="Change type policy for --verify-red (default: bugfix).",
    )
    p_plan.add_argument(
        "--runner-python",
        default=None,
        help="Path to the project Python interpreter for pytest instance collection.",
    )
    p_plan.add_argument(
        "--schema-version",
        type=int,
        choices=(1, 2),
        default=None,
        help="Explicit acceptance.yaml schema version (1 or 2).",
    )

    p_verify = subparsers.add_parser("verify", help="Run risk-tiered verification gate.")
    _add_common_flags(p_verify)
    p_verify.add_argument("change", nargs="?", default=None, help="Optional OpenSpec change name.")
    p_verify.add_argument("--base", required=True, help="Base Git revision.")
    p_verify.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_verify.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")
    p_verify.add_argument(
        "--stage",
        default="local",
        choices=("local", "stand", "all"),
        help="Verification stage (default: local).",
    )
    p_verify.add_argument("--review", default=None, help="Path to SHA-bound review.json (R3+).")
    p_verify.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")
    p_verify.add_argument(
        "--runner-python",
        default=None,
        help="Path to the project Python interpreter for test execution.",
    )
    p_verify.add_argument(
        "--write-receipt",
        default=None,
        help="Write a compact SHA-bound JSON verification receipt to PATH.",
    )
    p_verify.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 receipt signing key.",
    )
    p_verify.add_argument(
        "--enforce-independent-review",
        action="store_true",
        help="Require review.json reviewer_id to differ from commit authors in BASE..HEAD.",
    )

    p_accept = subparsers.add_parser(
        "accept",
        help="Verify all SHA-bound obligations and emit final acceptance verdict.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Example R4 dual_run receipt JSON (exit_code 0 = pass, 1 = fail, 2 = error):\n"
            "  {\n"
            '    "schema_version": 1,\n'
            '    "kind": "dual_run",\n'
            '    "base_sha": "<40-or-64-char BASE commit SHA>",\n'
            '    "head_sha": "<40-or-64-char HEAD commit SHA>",\n'
            '    "status": "pass",\n'
            '    "exit_code": 0\n'
            "  }"
        ),
    )
    _add_common_flags(p_accept)
    p_accept.add_argument("change", nargs="?", default=None, help="Optional OpenSpec change name.")
    p_accept.add_argument("--base", required=True, help="Base Git revision.")
    p_accept.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_accept.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")
    p_accept.add_argument("--review", default=None, help="Path to SHA-bound review.json (R3+).")
    p_accept.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")
    p_accept.add_argument(
        "--receipt",
        dest="receipts",
        action="append",
        default=[],
        help="Path to a SHA-bound JSON stage receipt (repeatable).",
    )
    p_accept.add_argument(
        "--receipt-dir",
        default=None,
        help="Optional directory containing SHA-bound *.json stage receipts.",
    )
    p_accept.add_argument(
        "--require-attestation",
        action="store_true",
        help="Require valid HMAC-SHA256 attestation on every stage receipt.",
    )
    p_accept.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 verification key.",
    )
    p_accept.add_argument(
        "--enforce-independent-review",
        action="store_true",
        help="Require review.json reviewer_id to differ from commit authors in BASE..HEAD.",
    )

    p_explain = subparsers.add_parser(
        "explain",
        help="Explain why change acceptance is allowed or blocked with actionable next steps.",
    )
    _add_common_flags(p_explain)
    p_explain.add_argument("change", nargs="?", default=None, help="Optional OpenSpec change name.")
    p_explain.add_argument("--base", required=True, help="Base Git revision.")
    p_explain.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_explain.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")
    p_explain.add_argument("--review", default=None, help="Path to SHA-bound review.json (R3+).")
    p_explain.add_argument("--tier", default=None, help="Declared risk tier (R0-R4).")
    p_explain.add_argument(
        "--receipt",
        dest="receipts",
        action="append",
        default=[],
        help="Path to a SHA-bound JSON stage receipt (repeatable).",
    )
    p_explain.add_argument(
        "--receipt-dir",
        default=None,
        help="Optional directory containing SHA-bound *.json stage receipts.",
    )
    p_explain.add_argument(
        "--require-attestation",
        action="store_true",
        help="Require valid HMAC-SHA256 attestation on every stage receipt.",
    )
    p_explain.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 verification key.",
    )
    p_explain.add_argument(
        "--enforce-independent-review",
        action="store_true",
        help="Require review.json reviewer_id to differ from commit authors in BASE..HEAD.",
    )

    p_init = subparsers.add_parser(
        "init",
        help="Idempotently scaffold [tool.custos] configuration in pyproject.toml.",
    )
    _add_common_flags(p_init)
    p_init.add_argument(
        "--profile",
        default="pure",
        help="Default acceptance profile hint (default: pure).",
    )
    p_init.add_argument(
        "--openspec",
        action="store_true",
        help="Enable openspec = true and create openspec/specs and openspec/changes.",
    )
    p_init.add_argument(
        "--sync-skills",
        action="store_true",
        help="Sync bundled role skills into .agents/skills.",
    )
    p_init.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing [tool.custos] section and force-resync skills.",
    )

    p_validate = subparsers.add_parser(
        "validate",
        help="Strictly validate a public custos contract document (YAML/JSON) offline.",
    )
    _add_common_flags(p_validate)
    p_validate.add_argument("path", help="Path to contract document (YAML or JSON).")
    p_validate.add_argument(
        "--kind",
        default="auto",
        choices=("auto", "acceptance", "profile", "review", "receipt", "scenarios"),
        help="Contract document kind (default: auto).",
    )

    p_attest = subparsers.add_parser(
        "attest",
        help="Validate and HMAC-SHA256 sign an unsigned receipt in an isolated trust boundary.",
    )
    _add_common_flags(p_attest)
    p_attest.add_argument("receipt", help="Path to an existing stage receipt JSON file.")
    p_attest.add_argument(
        "--output",
        default=None,
        help="Optional output path for the signed receipt (default: overwrite input).",
    )
    p_attest.add_argument(
        "--base",
        default=None,
        help="Optional base Git revision verified against receipt.base_sha.",
    )
    p_attest.add_argument(
        "--head",
        default="HEAD",
        help="Target Git revision verified against receipt.head_sha (default: HEAD).",
    )
    p_attest.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 signing key.",
    )

    p_archive = subparsers.add_parser("archive-check", help="Verify an archived OpenSpec change.")
    _add_common_flags(p_archive)
    p_archive.add_argument("archived", help="Archived change directory name or path.")
    p_archive.add_argument("--base", required=True, help="Base Git revision.")
    p_archive.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_archive.add_argument("--frozen", default=None, help="Frozen PLAN commit SHA.")

    p_dual = subparsers.add_parser(
        "dual-run",
        help="Compare trusted vs candidate custos CLIs and emit an R4 dual_run receipt.",
    )
    _add_common_flags(p_dual)
    p_dual.add_argument("--base", required=True, help="Base Git revision.")
    p_dual.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_dual.add_argument(
        "--trusted-cmd",
        required=True,
        help="Command invoking the trusted reference custos CLI.",
    )
    p_dual.add_argument(
        "--candidate-cmd",
        required=True,
        help="Command invoking the candidate custos CLI.",
    )
    p_dual.add_argument(
        "--scenario",
        dest="scenarios",
        action="append",
        default=[],
        help="CLI arguments to execute on both CLIs (repeatable; defaults to 'doctor').",
    )
    p_dual.add_argument(
        "--scenarios-file",
        default=None,
        help="Path to a YAML file declaring dual-run scenarios with independent expectations.",
    )
    p_dual.add_argument(
        "--allow-diff",
        dest="allow_diffs",
        action="append",
        default=[],
        help="Justified divergence '<error_code_or_scenario>:<reason>' (repeatable).",
    )
    p_dual.add_argument(
        "--write-receipt",
        default=None,
        help="Write a compact SHA-bound JSON dual_run receipt to PATH.",
    )
    p_dual.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 receipt signing key.",
    )

    p_evidence = subparsers.add_parser("evidence", help="Run non-importing AST evidence review.")
    _add_common_flags(p_evidence)
    p_evidence.add_argument("--base", required=True, help="Base Git revision.")
    p_evidence.add_argument("--head", default="HEAD", help="Target Git revision (default: HEAD).")
    p_evidence.add_argument(
        "--retire-review",
        default=None,
        help="Path to SHA-bound JSON verdict authorizing explicit test retirements.",
    )
    p_evidence.add_argument(
        "--plan",
        dest="plan_path",
        default=None,
        help="Optional acceptance.yaml v2 path to report affected_guarantees.",
    )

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
    p_hygiene.add_argument(
        "--base", default=None, help="Optional base Git revision recorded in hygiene receipt."
    )
    p_hygiene.add_argument(
        "--write-receipt",
        default=None,
        help="Write a compact SHA-bound JSON hygiene receipt to PATH.",
    )
    p_hygiene.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 receipt signing key.",
    )

    p_mutate = subparsers.add_parser("mutate", help="Run 4-state semantic mutation oracle.")
    _add_common_flags(p_mutate)
    p_mutate.add_argument("--base", default=None, help="Optional base Git revision for receipt.")
    p_mutate.add_argument("--suite", default=None, help="Optional mutation suite name.")
    p_mutate.add_argument(
        "--config", dest="mutate_config", default=None, help="Path to mutation suite YAML."
    )
    p_mutate.add_argument(
        "--write-receipt",
        default=None,
        help="Write a compact SHA-bound JSON mutation receipt to PATH.",
    )
    p_mutate.add_argument(
        "--attestation-key-env",
        default=None,
        help="Environment variable name holding the HMAC-SHA256 receipt signing key.",
    )

    p_skills = subparsers.add_parser("skills", help="Manage bundled role skill pack.")
    _add_common_flags(p_skills)
    skills_sub = p_skills.add_subparsers(dest="skills_action", required=True)
    p_sync = skills_sub.add_parser("sync", help="Sync bundled SKILL.md files to target directory.")
    _add_common_flags(p_sync)
    p_sync.add_argument("--target", default=None, help="Target skills directory.")
    p_sync.add_argument(
        "--force",
        action="store_true",
        help="Rewrite all bundled skill files and manifest even when contents match.",
    )
    p_status = skills_sub.add_parser("status", help="Inspect skill pack sync status and drift.")
    _add_common_flags(p_status)
    p_status.add_argument("--target", default=None, help="Target skills directory.")

    return parser


def _dispatch(args: argparse.Namespace, repo_root: Path, config: CustosConfig) -> CommandResult:
    """Dispatch a parsed CLI namespace to the matching module implementation."""
    cmd = args.command
    if cmd == "doctor":
        return run_doctor(repo_root, config, skills_target=args.skills_target)
    if cmd == "tier":
        return run_tier(repo_root, config, base=args.base, head=args.head, declared=args.declared)
    if cmd == "plan":
        return run_plan(
            repo_root,
            config,
            change=args.change,
            base=args.base,
            head=args.head,
            profile=args.profile,
            declared_tier=args.tier,
            allow_empty_reason=args.allow_empty_reason,
            freeze_instances=args.freeze_instances,
            freeze_dependencies=args.freeze_dependencies,
            verify_red=args.verify_red,
            change_type=args.change_type,
            runner_python=args.runner_python,
            schema_version=args.schema_version,
        )
    if cmd == "verify":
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
            runner_python=args.runner_python,
            write_receipt=args.write_receipt,
            attestation_key_env=args.attestation_key_env,
            enforce_independent_review=args.enforce_independent_review,
        )
    if cmd == "accept":
        return run_accept(
            repo_root,
            config,
            change=args.change,
            base=args.base,
            head=args.head,
            frozen=args.frozen,
            review_path=args.review,
            declared_tier=args.tier,
            receipt_paths=args.receipts,
            receipt_dir=args.receipt_dir,
            require_attestation=args.require_attestation,
            attestation_key_env=args.attestation_key_env,
            enforce_independent_review=args.enforce_independent_review,
        )
    if cmd == "explain":
        return run_explain(
            repo_root,
            config,
            change=args.change,
            base=args.base,
            head=args.head,
            frozen=args.frozen,
            review_path=args.review,
            declared_tier=args.tier,
            receipt_paths=args.receipts,
            receipt_dir=args.receipt_dir,
            require_attestation=args.require_attestation,
            attestation_key_env=args.attestation_key_env,
            enforce_independent_review=args.enforce_independent_review,
        )
    if cmd == "init":
        return run_init(
            repo_root,
            profile=args.profile,
            openspec=args.openspec,
            sync_skills=args.sync_skills,
            force=args.force,
        )
    if cmd == "validate":
        return run_validate(args.path, kind=args.kind)
    if cmd == "attest":
        return run_attest(
            repo_root,
            config,
            receipt_path=args.receipt,
            output_path=args.output,
            base=args.base,
            head=args.head,
            attestation_key_env=args.attestation_key_env,
        )
    if cmd == "archive-check":
        return run_archive_check(
            repo_root,
            config,
            archived=args.archived,
            base=args.base,
            head=args.head,
            frozen=args.frozen,
        )
    if cmd == "dual-run":
        return run_dual_run(
            repo_root,
            config,
            base=args.base,
            head=args.head,
            trusted_cmd=args.trusted_cmd,
            candidate_cmd=args.candidate_cmd,
            scenarios=args.scenarios,
            scenarios_file=args.scenarios_file,
            allow_diffs=args.allow_diffs,
            write_receipt=args.write_receipt,
            attestation_key_env=args.attestation_key_env,
        )
    if cmd == "evidence":
        return run_evidence(
            repo_root,
            config,
            base=args.base,
            head=args.head,
            retire_review_path=args.retire_review,
            plan_path=args.plan_path,
        )
    if cmd == "hygiene":
        return run_hygiene(
            repo_root,
            config,
            docs=args.docs,
            leaks=args.leaks,
            wheel=args.wheel,
            examples=args.examples,
            imports=args.imports,
            base=args.base,
            write_receipt=args.write_receipt,
            attestation_key_env=args.attestation_key_env,
        )
    if cmd == "mutate":
        return run_mutate(
            repo_root,
            config,
            suite=args.suite,
            config_path=args.mutate_config,
            base=args.base,
            write_receipt=args.write_receipt,
            attestation_key_env=args.attestation_key_env,
        )
    if cmd == "skills":
        target = args.target or config.skills_target
        if args.skills_action == "sync":
            return run_skills_sync(repo_root, target=target, force=args.force)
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
        sys.stdout.write(f"{format_result(result, early_fmt)}\n")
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
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive fallback
        result = CommandResult(
            command=args.command,
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "cli.unexpected_error", "message": str(exc)},),
        )

    if fmt == "text" and result.command == "explain" and "sections" in result.data:
        sys.stdout.write(f"{format_explain_text(result)}\n")
    else:
        sys.stdout.write(f"{format_result(result, fmt)}\n")
    return result.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
