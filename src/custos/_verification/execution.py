"""Stage execution (local tests, stand commands, and risk-gated verification)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from custos._adapters.pytest import (
    check_frozen_instances_executed,
    check_frozen_tests_executed,
    run_pytest,
    run_pytest_detailed,
)
from custos._adapters.unittest import run_unittest
from custos._contracts.applicability import (
    evaluate_obligation_evidence,
    expand_applicability_matrix,
)
from custos._contracts.obligations import ObligationState
from custos._contracts.profiles import validate_profile_obligations
from custos._contracts.traceability import validate_traceability
from custos._git import (
    GitError,
    list_changed_files,
    list_commit_identities,
    require_clean_checkout,
    resolve_rev,
)
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.planning import (
    check_frozen_dependencies_at_rev,
    check_frozen_tests,
    resolve_frozen_plan_tier,
    resolve_trusted_acceptance_doc,
    resolve_trusted_frozen_instances,
    resolve_trusted_frozen_inventory,
)
from custos._verification.receipts import (
    sanitized_subprocess_env,
    verify_review_verdict,
    write_receipt_file,
)
from custos.config import (
    CustosConfig,
    RiskDowngradeError,
    max_tier,
    resolve_effective_tier,
    tier_rank,
)
from custos.evidence import run_evidence

_TIER_R2_RANK = 2
_TIER_R3_RANK = 3
_TIER_R4_RANK = 4


def resolve_runner_python(
    repo_root: Path,
    config: CustosConfig,
    override: str | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve the Python interpreter used to run target repository tests.

    Preserves symlinks (via ``os.path.abspath`` rather than ``Path.resolve``)
    so POSIX virtual environments locate ``pyvenv.cfg`` via ``argv[0]``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    override : str or None, default=None
        Optional CLI override path for the Python interpreter.

    Returns
    -------
    tuple[Path | None, str | None]
        ``(python_path, error_message)``.
    """
    explicit = override or config.runner_python
    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        normalized = Path(os.path.abspath(candidate))  # noqa: PTH100
        if not normalized.is_file():
            return None, f"Configured runner_python not found: {normalized}"
        return normalized, None

    for rel in (Path(".venv/Scripts/python.exe"), Path(".venv/bin/python")):
        venv_py = repo_root / rel
        if venv_py.is_file():
            return Path(os.path.abspath(venv_py)), None  # noqa: PTH100

    return Path(os.path.abspath(sys.executable)), None  # noqa: PTH100


def run_test_runner(
    repo_root: Path,
    runner: str,
    python_exe: Path,
    *,
    attestation_key_env: str | None = None,
) -> tuple[bool, str, list[tuple[str, str, str]] | None]:
    """Execute the configured test runner subprocess (``pytest`` or ``unittest``).

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    runner : str
        Configured runner name (``"pytest"`` or ``"unittest"``).
    python_exe : Path
        Resolved Python interpreter path.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from the child process.

    Returns
    -------
    tuple[bool, str, list[tuple[str, str, str]] | None]
        ``(passed, output, junit_outcomes)``.
    """
    if runner == "pytest":
        passed, output, outcomes = run_pytest(
            repo_root, python_exe, attestation_key_env=attestation_key_env
        )
        return passed, output, outcomes
    passed, output = run_unittest(repo_root, python_exe, attestation_key_env=attestation_key_env)
    return passed, output, None


def run_stand_commands(
    repo_root: Path,
    commands: tuple[tuple[str, ...], ...],
    python_exe: Path,
    *,
    attestation_key_env: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute configured ``--stage stand`` commands with ``{python}`` substitution.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    commands : tuple[tuple[str, ...], ...]
        Ordered argv commands configured under ``[tool.custos].stand_commands``.
    python_exe : Path
        Resolved Python interpreter path.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from child processes.

    Returns
    -------
    tuple[list[dict[str, Any]], list[dict[str, Any]]]
        ``(command_results, errors)``.
    """
    env = sanitized_subprocess_env(
        extra={"PYTHONDONTWRITEBYTECODE": "1"},
        key_env=attestation_key_env,
    )
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    py_str = str(python_exe)

    for raw_cmd in commands:
        cmd = [py_str if part == "{python}" else part for part in raw_cmd]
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
            results.append({"command": cmd, "passed": False, "exit_code": EXIT_ERROR})
            errors.append(
                {
                    "code": "stand.command_failed",
                    "command": cmd,
                    "message": f"Failed to execute stand command {cmd}: {exc}",
                }
            )
            continue

        passed = proc.returncode == 0
        results.append({"command": cmd, "passed": passed, "exit_code": proc.returncode})
        if not passed:
            output = (proc.stdout + "\n" + proc.stderr).strip()
            errors.append(
                {
                    "code": "stand.command_failed",
                    "command": cmd,
                    "exit_code": proc.returncode,
                    "message": f"Stand command exited with code {proc.returncode}: {' '.join(cmd)}",
                    "details": output[-1000:],
                }
            )
    return results, errors


def run_verify(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str | None = None,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
    stage: str = "local",
    review_path: str | None = None,
    declared_tier: str | None = None,
    runner_python: str | None = None,
    write_receipt: str | None = None,
    attestation_key_env: str | None = None,
    enforce_independent_review: bool = False,
) -> CommandResult:
    """Execute risk-tiered verification gates (``R0``-``R4``) across ``base..head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    change : str or None, default=None
        Optional OpenSpec change name containing ``acceptance.yaml``.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    frozen : str or None, default=None
        Optional ``PLAN`` commit SHA overriding or supplying the frozen test baseline.
    stage : str, default="local"
        Verification stage (``"local"``, ``"stand"``, or ``"all"``).
    review_path : str or None, default=None
        Path to SHA-bound ``review.json`` required for ``R3+``.
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier.
    runner_python : str or None, default=None
        Optional Python interpreter path overriding ``[tool.custos].runner_python``.
    write_receipt : str or None, default=None
        Optional file path where a SHA-bound JSON receipt will be written.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 signing key.
    enforce_independent_review : bool, default=False
        When ``True``, enforce that ``review.json`` ``reviewer_id`` differs from
        all commit authors and committers in ``base..head``.

    Returns
    -------
    CommandResult
        Structured verification report with exit code ``0``, ``1``, or ``2``.
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changed = list_changed_files(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="verify",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    acceptance_doc: dict[str, Any] | None = None
    if change is not None:
        acc_path = repo_root / "openspec" / "changes" / change / "acceptance.yaml"
        if acc_path.is_file():
            try:
                loaded = yaml.safe_load(acc_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    acceptance_doc = loaded
            except (OSError, yaml.YAMLError) as exc:
                return CommandResult(
                    command="verify",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={},
                    errors=({"code": "plan.acceptance_invalid", "message": str(exc)},),
                )

    frozen_tier, frozen_tier_errors = resolve_frozen_plan_tier(
        repo_root,
        acceptance_doc=acceptance_doc,
        frozen_arg=frozen,
        change=change,
        declared_tier=declared_tier,
    )
    if frozen_tier_errors:
        return CommandResult(
            command="verify",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "frozen_tier": frozen_tier,
                "declared_tier": declared_tier,
            },
            errors=tuple(frozen_tier_errors),
        )

    effective_declared = declared_tier
    if effective_declared is None and frozen_tier is not None:
        effective_declared = frozen_tier
    elif effective_declared is not None and frozen_tier is not None:
        effective_declared = max_tier(effective_declared, frozen_tier)
    elif effective_declared is None and acceptance_doc is not None:
        raw_tier = acceptance_doc.get("risk_tier")
        if isinstance(raw_tier, str):
            effective_declared = raw_tier

    try:
        effective_tier, floor_tier, _per_file = resolve_effective_tier(
            changed, config, declared=effective_declared
        )
    except RiskDowngradeError as exc:
        return CommandResult(
            command="verify",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "floor_tier": exc.floor,
                "declared_tier": exc.declared,
            },
            errors=({"code": exc.code, "message": str(exc)},),
        )

    rank = tier_rank(effective_tier)
    errors: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    run_local = stage in ("local", "all")
    run_stand = stage in ("stand", "all")
    junit_outcomes: list[tuple[str, str, str]] | None = None
    detailed_outcomes: list[tuple[str, str, str, str]] | None = None

    effective_key_env = attestation_key_env or config.attestation_key_env
    if rank >= 1:
        ev_res = run_evidence(repo_root, config, base=base_sha, head=head_sha)
        checks["evidence"] = ev_res.status
        if ev_res.exit_code != EXIT_OK:
            errors.extend(ev_res.errors)

        if run_local:
            python_exe, py_err = resolve_runner_python(repo_root, config, override=runner_python)
            if python_exe is None:
                return CommandResult(
                    command="verify",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={
                        "base_sha": base_sha,
                        "head_sha": head_sha,
                        "effective_tier": effective_tier,
                    },
                    errors=({"code": "tests.runner_python_missing", "message": py_err or ""},),
                )

            if config.runner == "pytest":
                tests_ok, test_output, detailed_outcomes = run_pytest_detailed(
                    repo_root, python_exe, attestation_key_env=effective_key_env
                )
                junit_outcomes = (
                    [(cls, base_n, outcome) for cls, base_n, _raw_n, outcome in detailed_outcomes]
                    if detailed_outcomes is not None
                    else None
                )
            else:
                tests_ok, test_output, junit_outcomes = run_test_runner(
                    repo_root,
                    config.runner,
                    python_exe,
                    attestation_key_env=effective_key_env,
                )
            local_report = {
                "runner": config.runner,
                "python": str(python_exe),
                "passed": tests_ok,
            }
            checks["tests"] = local_report
            checks["local"] = local_report
            if not tests_ok:
                errors.append(
                    {
                        "code": "tests.failed",
                        "message": f"Test runner '{config.runner}' failed.",
                        "details": test_output[-1000:],
                    }
                )

    plan_sha: str | None = None
    trusted_acceptance_doc = acceptance_doc
    if rank >= _TIER_R2_RANK:
        frozen_inventory, plan_sha, plan_errors, is_plan_tool_error = (
            resolve_trusted_frozen_inventory(
                repo_root,
                config,
                base_sha=base_sha,
                head_sha=head_sha,
                acceptance_doc=acceptance_doc,
                frozen_arg=frozen,
                change=change,
            )
        )
        if is_plan_tool_error:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                },
                errors=tuple(plan_errors),
            )
        errors.extend(plan_errors)

        trusted_acceptance_doc, acc_tamper_errors = resolve_trusted_acceptance_doc(
            repo_root,
            plan_sha=plan_sha,
            acceptance_doc=acceptance_doc,
            change=change,
        )
        errors.extend(acc_tamper_errors)

        if frozen_inventory is None:
            errors.append(
                {
                    "code": "plan.acceptance_missing",
                    "message": (
                        "R2+ verification requires a frozen PLAN (acceptance.yaml or --frozen SHA)."
                    ),
                }
            )
        else:
            frozen_count = sum(len(tests) for tests in frozen_inventory.values())
            raw_reason = (
                trusted_acceptance_doc.get("allow_empty_reason")
                if trusted_acceptance_doc is not None
                else None
            )
            has_empty_reason = isinstance(raw_reason, str) and bool(raw_reason.strip())
            if frozen_count == 0 and not has_empty_reason:
                errors.append(
                    {
                        "code": "plan.empty_frozen_tests",
                        "message": (
                            "R2+ verification requires at least one frozen test_* function "
                            "(or an explicit allow_empty_reason in acceptance.yaml)."
                        ),
                    }
                )
            freeze_violations = check_frozen_tests(
                repo_root, head_sha, frozen_inventory, plan_sha=plan_sha
            )
            checks["frozen_tests"] = (
                "fail" if freeze_violations or plan_errors or acc_tamper_errors else "pass"
            )
            errors.extend(freeze_violations)
            if junit_outcomes is not None and frozen_count > 0:
                exec_violations = check_frozen_tests_executed(frozen_inventory, junit_outcomes)
                checks["frozen_tests_executed"] = "fail" if exec_violations else "pass"
                errors.extend(exec_violations)

            frozen_instances, inst_tamper_errors = resolve_trusted_frozen_instances(
                repo_root,
                plan_sha=plan_sha,
                acceptance_doc=trusted_acceptance_doc,
                change=change,
            )
            errors.extend(inst_tamper_errors)
            if frozen_instances and detailed_outcomes is not None:
                inst_violations = check_frozen_instances_executed(
                    frozen_instances, detailed_outcomes
                )
                checks["frozen_instances_executed"] = "fail" if inst_violations else "pass"
                errors.extend(inst_violations)

            raw_frozen_deps = (
                trusted_acceptance_doc.get("frozen_dependencies")
                if trusted_acceptance_doc is not None
                else None
            )
            if isinstance(raw_frozen_deps, dict) and raw_frozen_deps:
                dep_violations = check_frozen_dependencies_at_rev(
                    repo_root,
                    head_sha,
                    raw_frozen_deps,
                    plan_sha=plan_sha,
                    frozen_inventory=frozen_inventory,
                )
                checks["frozen_dependencies"] = "fail" if dep_violations else "pass"
                errors.extend(dep_violations)

    if (
        isinstance(trusted_acceptance_doc, dict)
        and trusted_acceptance_doc.get("obligations") is not None
    ):
        prof_obs_errors = validate_profile_obligations(
            trusted_acceptance_doc.get("obligations"),
            profile_name=str(trusted_acceptance_doc.get("profile", "<plan>")),
        )
        if prof_obs_errors:
            checks["profile_obligations"] = "fail"
            errors.extend(prof_obs_errors)

    matrix_summary: dict[str, Any] | None = None
    if trusted_acceptance_doc is not None and isinstance(
        trusted_acceptance_doc.get("requirements"), dict
    ):
        trace_errors = validate_traceability(repo_root, trusted_acceptance_doc, change=change)
        checks["traceability"] = "fail" if trace_errors else "pass"
        errors.extend(trace_errors)

        obligations, matrix_schema_errors = expand_applicability_matrix(trusted_acceptance_doc)
        errors.extend(matrix_schema_errors)
        if obligations and run_local:
            evidence_list, obl_errors = evaluate_obligation_evidence(obligations, detailed_outcomes)
            checks["matrix"] = "fail" if (obl_errors or matrix_schema_errors) else "pass"
            errors.extend(obl_errors)
            counts = {
                state.value: sum(1 for ev in evidence_list if ev.state == state)
                for state in ObligationState
            }
            matrix_summary = {
                "counts": counts,
                "obligations": [ev.to_dict() for ev in evidence_list],
            }

    if rank >= _TIER_R3_RANK:
        enforce_indep = enforce_independent_review or config.enforce_reviewer_independence
        commit_ids = (
            list_commit_identities(repo_root, base_sha, head_sha) if enforce_indep else None
        )
        review_doc, review_errors, is_tool_error = verify_review_verdict(
            review_path,
            base_sha=base_sha,
            head_sha=head_sha,
            enforce_independence=enforce_indep,
            commit_identities=commit_ids,
        )
        checks["review"] = "pass" if not review_errors else "fail"
        if is_tool_error:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                },
                errors=tuple(review_errors),
            )
        errors.extend(review_errors)
        if review_doc is not None:
            checks["review_verdict"] = review_doc.get("verdict")

    if run_stand:
        if not config.stand_commands:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "stage": stage,
                },
                errors=(
                    {
                        "code": "stand.commands_unconfigured",
                        "message": (
                            f"verify --stage {stage} requires [tool.custos].stand_commands "
                            "in pyproject.toml."
                        ),
                    },
                ),
            )
        python_exe, py_err = resolve_runner_python(repo_root, config, override=runner_python)
        if python_exe is None:
            return CommandResult(
                command="verify",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "stage": stage,
                },
                errors=({"code": "tests.runner_python_missing", "message": py_err or ""},),
            )
        stand_results, stand_errors = run_stand_commands(
            repo_root,
            config.stand_commands,
            python_exe,
            attestation_key_env=effective_key_env,
        )
        checks["stand"] = stand_results
        errors.extend(stand_errors)

    remaining_obligations: list[str] = []
    if rank >= 1 and not run_local:
        remaining_obligations.append("stage:local")
    if rank >= _TIER_R3_RANK:
        if not run_stand:
            remaining_obligations.append("stage:stand")
        remaining_obligations.append("mutate")
    if rank >= _TIER_R4_RANK:
        remaining_obligations.append("dual_run")

    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "stage": stage,
        "verification_scope": f"stage:{stage}",
        "remaining_obligations": remaining_obligations,
        "dual_run_required": rank >= _TIER_R4_RANK,
        "checks": checks,
    }
    if matrix_summary is not None:
        data["matrix"] = matrix_summary

    if errors:
        result = CommandResult(
            command="verify",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    else:
        result = CommandResult(command="verify", status="pass", exit_code=EXIT_OK, data=data)

    if write_receipt is not None:
        raw_profile = (
            trusted_acceptance_doc.get("profile")
            if isinstance(trusted_acceptance_doc, dict)
            else None
        )
        profile_name = raw_profile if isinstance(raw_profile, str) and raw_profile else None
        write_receipt_file(
            write_receipt,
            {
                "schema_version": 1,
                "kind": "verify",
                "stage": stage,
                "base_sha": base_sha,
                "head_sha": head_sha,
                "effective_tier": effective_tier,
                "status": result.status,
                "exit_code": result.exit_code,
                "checks": checks,
            },
            key_env=attestation_key_env or config.attestation_key_env,
            profile=profile_name,
        )
    return result
