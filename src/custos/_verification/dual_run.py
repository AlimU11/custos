"""Native R4 dual-run comparison and SHA-bound ``dual_run`` receipt producer."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from custos._git import GitError, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.receipts import sanitized_subprocess_env, write_receipt_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from custos.config import CustosConfig


@dataclass(frozen=True)
class _DualRunScenario:
    """Internal normalized representation of one dual-run scenario."""

    scenario_id: str
    command: str
    expected_exit_code: int | None = None
    expected_error_codes: tuple[str, ...] | None = None


def _load_scenarios_file(
    scenarios_file: str,
) -> tuple[list[_DualRunScenario], str | None]:
    """Load and validate a YAML scenarios file for ``custos dual-run``."""
    path = Path(scenarios_file)
    if not path.is_file():
        return [], f"Scenarios file not found: {path}"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], f"Failed to parse scenarios file {path}: {exc}"
    if not isinstance(raw, dict) or not isinstance(raw.get("scenarios"), list):
        return [], f"Scenarios file {path} must contain a top-level 'scenarios' list."

    from custos._contracts.schemas import validate_scenarios_doc  # noqa: PLC0415

    schema_errors = validate_scenarios_doc(raw)
    if schema_errors:
        return [], str(schema_errors[0]["message"])

    loaded: list[_DualRunScenario] = []
    for idx, entry in enumerate(raw["scenarios"]):
        if not isinstance(entry, dict):
            return [], f"Scenarios file {path} entry [{idx}] must be a mapping."
        cmd = entry.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
            return [], f"Scenarios file {path} entry [{idx}] requires a non-empty string 'command'."
        raw_id = entry.get("id")
        if raw_id is None:
            sid = f"scenario-{idx}"
        elif isinstance(raw_id, str) and raw_id.strip():
            sid = raw_id.strip()
        else:
            return [], f"Scenarios file {path} entry [{idx}] 'id' must be a non-empty string."

        exp_exit: int | None = None
        exp_codes: tuple[str, ...] | None = None
        expected = entry.get("expected")
        if expected is not None:
            if not isinstance(expected, dict):
                return [], f"Scenarios file {path} entry '{sid}' 'expected' must be a mapping."
            if "exit_code" in expected:
                raw_exit = expected["exit_code"]
                if isinstance(raw_exit, bool) or not isinstance(raw_exit, int):
                    return (
                        [],
                        f"Scenarios file {path} entry '{sid}' expected.exit_code must be an int.",
                    )
                exp_exit = raw_exit
            if "error_codes" in expected:
                raw_codes = expected["error_codes"]
                if not isinstance(raw_codes, list) or not all(
                    isinstance(c, str) and c.strip() for c in raw_codes
                ):
                    return (
                        [],
                        (
                            f"Scenarios file {path} entry '{sid}' expected.error_codes must be a "
                            "list of non-empty strings."
                        ),
                    )
                exp_codes = tuple(c.strip() for c in raw_codes)
        loaded.append(
            _DualRunScenario(
                scenario_id=sid,
                command=cmd.strip(),
                expected_exit_code=exp_exit,
                expected_error_codes=exp_codes,
            )
        )
    return loaded, None


def _check_expectation(
    spec: _DualRunScenario,
    candidate_rc: int,
    candidate_errors: list[str],
) -> tuple[bool | None, str | None]:
    """Evaluate optional independent expectations against candidate outcomes."""
    if spec.expected_exit_code is None and spec.expected_error_codes is None:
        return None, None
    reasons: list[str] = []
    if spec.expected_exit_code is not None and candidate_rc != spec.expected_exit_code:
        reasons.append(f"expected exit_code={spec.expected_exit_code}, got {candidate_rc}")
    if spec.expected_error_codes is not None:
        if not spec.expected_error_codes:
            if candidate_errors:
                reasons.append(f"expected no error_codes, got {candidate_errors}")
        else:
            missing = [c for c in spec.expected_error_codes if c not in candidate_errors]
            if missing:
                reasons.append(
                    f"expected error_codes {list(spec.expected_error_codes)}, "
                    f"missing {missing} (got {candidate_errors})"
                )
    if reasons:
        return False, "; ".join(reasons)
    return True, None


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


def _probe_version(
    base_cmd: list[str],
    repo_root: Path,
    *,
    attestation_key_env: str | None = None,
) -> str | None:
    """Best-effort probe of a CLI binary's ``--version`` output."""
    env = sanitized_subprocess_env(
        extra={"PYTHONDONTWRITEBYTECODE": "1"},
        key_env=attestation_key_env,
    )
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
    *,
    attestation_key_env: str | None = None,
) -> tuple[int, list[str], str, str | None]:
    """Execute one CLI scenario and return ``(exit_code, error_codes, output, spawn_error)``."""
    env = sanitized_subprocess_env(
        extra={"PYTHONDONTWRITEBYTECODE": "1"},
        key_env=attestation_key_env,
    )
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
    scenarios_file: str | None = None,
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
    scenarios_file : str or None, default=None
        Optional YAML file declaring scenarios with independent ``expected`` oracles.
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

    scenario_specs: list[_DualRunScenario] = []
    if scenarios_file is not None:
        file_specs, file_err = _load_scenarios_file(scenarios_file)
        if file_err is not None:
            return CommandResult(
                command="dual-run",
                status="error",
                exit_code=EXIT_ERROR,
                data={"scenarios_file": scenarios_file},
                errors=({"code": "dual_run.invalid_scenarios_file", "message": file_err},),
            )
        scenario_specs.extend(file_specs)

    offset = len(scenario_specs)
    scenario_specs.extend(
        _DualRunScenario(scenario_id=f"scenario-{offset + idx}", command=raw_s)
        for idx, raw_s in enumerate(scenarios)
    )
    if not scenario_specs:
        scenario_specs.append(_DualRunScenario(scenario_id="scenario-0", command="doctor"))

    trusted_version = _probe_version(trusted_argv, repo_root, attestation_key_env=key_env)
    candidate_version = _probe_version(candidate_argv, repo_root, attestation_key_env=key_env)

    scenario_reports: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for spec in scenario_specs:
        raw_scenario = spec.command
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

        scenario_id = spec.scenario_id
        t_rc, t_errs, _t_out, t_spawn_err = _run_cli_scenario(
            trusted_argv, scenario_argv, repo_root, attestation_key_env=key_env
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
            candidate_argv, scenario_argv, repo_root, attestation_key_env=key_env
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

        expectation_met, exp_fail_reason = _check_expectation(spec, c_rc, c_errs)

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
        if expectation_met is not None:
            report["expectation_met"] = expectation_met
        scenario_reports.append(report)

        if expectation_met is False:
            errors.append(
                {
                    "code": "dual_run.expectation_failed",
                    "scenario_id": scenario_id,
                    "scenario": raw_scenario,
                    "candidate_exit_code": c_rc,
                    "candidate_errors": c_errs,
                    "message": (
                        f"Dual-run scenario '{scenario_id}' failed independent expectation: "
                        f"{exp_fail_reason}."
                    ),
                }
            )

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
