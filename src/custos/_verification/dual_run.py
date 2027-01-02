"""Native R4 dual-run comparison and SHA-bound ``dual_run`` receipt producer."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from typing import TYPE_CHECKING, Any

from custos._git import GitError, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.receipts import write_receipt_file

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from custos.config import CustosConfig


def _split_command(cmd_str: str) -> list[str]:
    """Split a shell-like command string into argv tokens across POSIX and Windows."""
    is_windows = os.name == "nt"
    parts = shlex.split(cmd_str, posix=not is_windows)
    if is_windows:
        cleaned: list[str] = []
        for token in parts:
            if len(token) >= 2 and token[0] == token[-1] and token[0] in {'"', "'"}:  # noqa: PLR2004
                cleaned.append(token[1:-1])
            else:
                cleaned.append(token)
        return cleaned
    return parts


def _probe_version(base_cmd: list[str], repo_root: Path) -> str | None:
    """Best-effort probe of a CLI binary's ``--version`` output."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        proc = subprocess.run(
            [*base_cmd, "--version"],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    raw = (proc.stdout or proc.stderr).strip()
    if not raw:
        return None
    first_line = raw.splitlines()[0].strip()
    if first_line.lower().startswith("custos "):
        return first_line.split(" ", 1)[1].strip() or None
    return first_line


def _run_cli_scenario(
    base_cmd: list[str],
    scenario_args: list[str],
    repo_root: Path,
) -> tuple[int, list[str], str, str | None]:
    """Execute one CLI scenario and return ``(exit_code, error_codes, output, spawn_error)``."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    has_repo_flag = any(arg == "--repo" or arg.startswith("--repo=") for arg in scenario_args)
    cmd = (
        [*base_cmd, *scenario_args]
        if has_repo_flag
        else [*base_cmd, "--repo", str(repo_root), *scenario_args]
    )
    try:
        proc = subprocess.run(
            cmd,
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        return EXIT_ERROR, [], "", f"Failed to execute command {cmd}: {exc}"

    error_codes: list[str] = []
    stdout = proc.stdout.strip()
    if stdout:
        try:
            doc = json.loads(stdout)
        except json.JSONDecodeError:
            doc = None
        if isinstance(doc, dict) and isinstance(doc.get("errors"), list):
            error_codes = sorted(
                err["code"]
                for err in doc["errors"]
                if isinstance(err, dict) and isinstance(err.get("code"), str)
            )
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode, error_codes, combined[-1000:], None


def _parse_allow_diffs(allow_diffs: Sequence[str]) -> tuple[dict[str, str], str | None]:
    """Parse ``<key>:<reason>`` allow-diff specifications."""
    mapping: dict[str, str] = {}
    for entry in allow_diffs:
        if ":" not in entry:
            return {}, f"Invalid --allow-diff specification {entry!r}; expected '<key>:<reason>'."
        key, reason = entry.split(":", 1)
        key = key.strip()
        reason = reason.strip()
        if not key or not reason:
            return {}, f"Invalid --allow-diff specification {entry!r}; expected '<key>:<reason>'."
        mapping[key] = reason
    return mapping, None


def run_dual_run(
    repo_root: Path,
    config: CustosConfig,
    *,
    base: str,
    head: str = "HEAD",
    trusted_cmd: str,
    candidate_cmd: str,
    scenarios: Sequence[str] = (),
    allow_diffs: Sequence[str] = (),
    write_receipt: str | None = None,
    attestation_key_env: str | None = None,
) -> CommandResult:
    """Compare trusted vs candidate ``custos`` CLI outcomes and optionally write an R4 receipt.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory (must be clean).
    config : CustosConfig
        Loaded ``custos`` configuration.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    trusted_cmd : str
        Command string invoking the trusted reference ``custos`` CLI.
    candidate_cmd : str
        Command string invoking the candidate ``custos`` CLI.
    scenarios : Sequence[str], default=()
        CLI argument strings executed against both CLIs (defaults to ``("doctor",)``).
    allow_diffs : Sequence[str], default=()
        Explicit ``"<error_code_or_scenario>:<reason>"`` justifications for expected divergences.
    write_receipt : str or None, default=None
        Optional file path where a SHA-bound ``kind: "dual_run"`` receipt will be written.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 signing key.

    Returns
    -------
    CommandResult
        Structured comparison report with exit code ``0`` (all matched or justified),
        ``1`` (unexpected divergence), or ``2`` (dirty checkout or invalid input/command).
    """
    key_env = attestation_key_env or config.attestation_key_env
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
    except GitError as exc:
        return CommandResult(
            command="dual-run",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    try:
        trusted_argv = _split_command(trusted_cmd)
        candidate_argv = _split_command(candidate_cmd)
    except ValueError as exc:
        return CommandResult(
            command="dual-run",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "dual_run.invalid_command", "message": str(exc)},),
        )

    if not trusted_argv or not candidate_argv:
        return CommandResult(
            command="dual-run",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=(
                {
                    "code": "dual_run.invalid_command",
                    "message": "Both --trusted-cmd and --candidate-cmd must be non-empty.",
                },
            ),
        )

    allow_map, allow_err = _parse_allow_diffs(allow_diffs)
    if allow_err is not None:
        return CommandResult(
            command="dual-run",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "dual_run.invalid_allow_diff", "message": allow_err},),
        )

    effective_scenarios = list(scenarios) if scenarios else ["doctor"]
    trusted_version = _probe_version(trusted_argv, repo_root)
    candidate_version = _probe_version(candidate_argv, repo_root)

    scenario_reports: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for idx, raw_scenario in enumerate(effective_scenarios):
        try:
            scenario_argv = _split_command(raw_scenario)
        except ValueError as exc:
            return CommandResult(
                command="dual-run",
                status="error",
                exit_code=EXIT_ERROR,
                data={},
                errors=({"code": "dual_run.invalid_scenario", "message": str(exc)},),
            )

        scenario_id = f"scenario-{idx}"
        t_rc, t_errs, _t_out, t_spawn_err = _run_cli_scenario(
            trusted_argv, scenario_argv, repo_root
        )
        if t_spawn_err is not None:
            return CommandResult(
                command="dual-run",
                status="error",
                exit_code=EXIT_ERROR,
                data={"base_sha": base_sha, "head_sha": head_sha},
                errors=({"code": "dual_run.command_error", "message": t_spawn_err},),
            )

        c_rc, c_errs, _c_out, c_spawn_err = _run_cli_scenario(
            candidate_argv, scenario_argv, repo_root
        )
        if c_spawn_err is not None:
            return CommandResult(
                command="dual-run",
                status="error",
                exit_code=EXIT_ERROR,
                data={"base_sha": base_sha, "head_sha": head_sha},
                errors=({"code": "dual_run.command_error", "message": c_spawn_err},),
            )

        exact_match = t_rc == c_rc and t_errs == c_errs
        allowed_reason: str | None = None
        if not exact_match:
            if scenario_id in allow_map:
                allowed_reason = allow_map[scenario_id]
            elif raw_scenario in allow_map:
                allowed_reason = allow_map[raw_scenario]
            else:
                diff_codes = sorted(set(t_errs) ^ set(c_errs))
                if diff_codes and all(code in allow_map for code in diff_codes):
                    allowed_reason = "; ".join(sorted({allow_map[code] for code in diff_codes}))

        report: dict[str, Any] = {
            "id": scenario_id,
            "scenario": raw_scenario,
            "trusted_exit_code": t_rc,
            "candidate_exit_code": c_rc,
            "trusted_errors": t_errs,
            "candidate_errors": c_errs,
            "match": exact_match,
            "allowed_diff_reason": allowed_reason,
        }
        scenario_reports.append(report)

        if not exact_match and allowed_reason is None:
            errors.append(
                {
                    "code": "dual_run.unexpected_diff",
                    "scenario_id": scenario_id,
                    "scenario": raw_scenario,
                    "trusted_exit_code": t_rc,
                    "candidate_exit_code": c_rc,
                    "trusted_errors": t_errs,
                    "candidate_errors": c_errs,
                    "message": (
                        f"Dual-run divergence on '{raw_scenario}': "
                        f"trusted(exit={t_rc}, errors={t_errs}) != "
                        f"candidate(exit={c_rc}, errors={c_errs})."
                    ),
                }
            )

    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "trusted_version": trusted_version,
        "candidate_version": candidate_version,
        "scenarios": scenario_reports,
    }
    if errors:
        result = CommandResult(
            command="dual-run",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    else:
        result = CommandResult(command="dual-run", status="pass", exit_code=EXIT_OK, data=data)

    if write_receipt is not None:
        write_receipt_file(
            write_receipt,
            {
                "schema_version": 1,
                "kind": "dual_run",
                "base_sha": base_sha,
                "head_sha": head_sha,
                "status": result.status,
                "exit_code": result.exit_code,
                "trusted_version": trusted_version,
                "candidate_version": candidate_version,
                "scenarios": scenario_reports,
            },
            key_env=key_env,
        )
    return result
