"""Structured acceptance explanation (``custos explain``) and onboarding (``custos init``)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.acceptance import run_accept
from custos.skills import run_skills_sync

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from custos.config import CustosConfig


def _obligation_hint(
    obligation: str,
    *,
    base: str,
    change: str | None = None,
    frozen: str | None = None,
) -> str:
    """Return a concrete CLI hint for satisfying a missing acceptance obligation."""
    change_part = f" {change}" if change else ""
    frozen_part = f" --frozen {frozen}" if frozen else ""
    if obligation == "stage:local" or "(test)" in obligation:
        return (
            f"Run: custos verify{change_part} --base {base}{frozen_part} "
            "--stage local --write-receipt verify_local.json"
        )
    if obligation == "stage:stand" or "(stand)" in obligation:
        return (
            f"Run: custos verify{change_part} --base {base}{frozen_part} "
            "--stage stand --write-receipt verify_stand.json"
        )
    if obligation == "mutate" or "(mutate)" in obligation:
        return f"Run: custos mutate --base {base} --write-receipt mutate.json"
    if obligation == "dual_run" or "(dual_run)" in obligation:
        return (
            f"Run: custos dual-run --base {base} --trusted-cmd <CMD> "
            "--candidate-cmd <CMD> --write-receipt dual_run.json"
        )
    if "(examples)" in obligation:
        return f"Run: custos hygiene --examples --base {base} --write-receipt hygiene.json"
    if "(matrix)" in obligation:
        return (
            f"Run: custos verify{change_part} --base {base}{frozen_part} "
            "--stage local --write-receipt verify_local.json (ensuring all matrix checks pass)"
        )
    if "(review)" in obligation or obligation == "review":
        return "Provide a passing SHA-bound review.json via --review review.json"
    return f"Provide passing SHA-bound receipt covering '{obligation}'"


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def run_explain(
    repo_root: Path,
    config: CustosConfig,
    *,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
    change: str | None = None,
    review_path: str | None = None,
    declared_tier: str | None = None,
    receipt_paths: Sequence[str] = (),
    receipt_dir: str | None = None,
    require_attestation: bool = False,
    attestation_key_env: str | None = None,
    enforce_independent_review: bool = False,
) -> CommandResult:
    """Evaluate Git-trusted acceptance obligations and explain why acceptance passed or blocked.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    frozen : str or None, default=None
        Optional frozen ``PLAN`` commit SHA.
    change : str or None, default=None
        Optional OpenSpec change name.
    review_path : str or None, default=None
        Optional path to SHA-bound ``review.json``.
    declared_tier : str or None, default=None
        Optional declared risk tier override (escalation only).
    receipt_paths : Sequence[str], default=()
        Explicit paths to SHA-bound JSON stage receipt files.
    receipt_dir : str or None, default=None
        Optional directory containing ``*.json`` stage receipts.
    require_attestation : bool, default=False
        When ``True``, require valid HMAC-SHA256 signatures on all receipts.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 verification key.
    enforce_independent_review : bool, default=False
        When ``True``, require ``review.json`` ``reviewer_id`` to differ from
        commit authors/committers in ``BASE..HEAD``.

    Returns
    -------
    CommandResult
        Structured diagnostic result with categorized ``sections`` and ordered
        ``next_actions`` (exit code ``0`` when accepted, ``1`` when blocked,
        ``2`` on tool/input error).
    """
    accept_res = run_accept(
        repo_root,
        config,
        base=base,
        head=head,
        frozen=frozen,
        change=change,
        review_path=review_path,
        declared_tier=declared_tier,
        receipt_paths=receipt_paths,
        receipt_dir=receipt_dir,
        require_attestation=require_attestation,
        attestation_key_env=attestation_key_env,
        enforce_independent_review=enforce_independent_review,
    )
    if accept_res.exit_code == EXIT_ERROR:
        return CommandResult(
            command="explain",
            status="error",
            exit_code=EXIT_ERROR,
            data=dict(accept_res.data),
            errors=accept_res.errors,
        )

    acc_data = accept_res.data
    errors = list(accept_res.errors)
    checks = acc_data.get("checks", {}) if isinstance(acc_data.get("checks"), dict) else {}
    accepted = bool(acc_data.get("accepted", False))
    effective_tier = str(acc_data.get("effective_tier", ""))
    floor_tier = str(acc_data.get("floor_tier", ""))

    risk_errors = [e for e in errors if str(e.get("code", "")).startswith("risk.")]
    plan_errors = [
        e
        for e in errors
        if str(e.get("code", "")).startswith(("plan.", "tests.", "profile."))
    ]
    rebound_deps = [e for e in errors if e.get("code") == "plan.frozen_dependency_rebound"]
    modified_deps = [e for e in errors if e.get("code") == "plan.frozen_dependency_modified"]
    review_errors = [e for e in errors if str(e.get("code", "")).startswith("review.")]
    attest_errors = [
        e for e in errors if str(e.get("code", "")).startswith("accept.attestation_")
    ]
    receipt_errors = [
        e
        for e in errors
        if str(e.get("code", "")).startswith("accept.receipt_")
    ]

    required_obs: list[str] = list(acc_data.get("required_obligations", []))
    satisfied_obs: set[str] = set(acc_data.get("satisfied_obligations", []))
    obligation_rows: list[dict[str, Any]] = []
    next_actions: list[str] = []

    for err in risk_errors:
        _append_unique(
            next_actions,
            f"Resolve risk tier violation ({err.get('code')}): {err.get('message')}",
        )

    for err in rebound_deps:
        _append_unique(
            next_actions,
            f"Restore frozen binding for {err.get('test')} "
            f"({err.get('expected')} -> {err.get('observed')}) or re-plan.",
        )

    for err in modified_deps:
        _append_unique(
            next_actions,
            f"Revert changes to frozen dependency "
            f"{err.get('path')}::{err.get('symbol')} or re-plan.",
        )

    for err in plan_errors:
        if err not in rebound_deps and err not in modified_deps:
            _append_unique(
                next_actions,
                f"Fix frozen plan issue ({err.get('code')}): {err.get('message')}",
            )

    for err in review_errors:
        _append_unique(
            next_actions,
            f"Resolve review gate ({err.get('code')}): {err.get('message')}",
        )

    for err in attest_errors:
        _append_unique(
            next_actions,
            f"Resolve receipt attestation ({err.get('code')}): {err.get('message')}",
        )

    for err in receipt_errors:
        _append_unique(
            next_actions,
            f"Regenerate failing/mismatched receipt ({err.get('code')}): {err.get('message')}",
        )

    for ob in required_obs:
        if ob in satisfied_obs:
            obligation_rows.append({"obligation": ob, "status": "PASS", "hint": ""})
        else:
            hint = _obligation_hint(ob, base=base, change=change, frozen=frozen)
            obligation_rows.append({"obligation": ob, "status": "WAIT", "hint": hint})
            _append_unique(next_actions, hint)

    if plan_errors:
        frozen_status = "FAIL"
    elif "frozen_tests" in checks or "frozen_dependencies" in checks:
        frozen_status = "PASS"
    else:
        frozen_status = "N/A"

    if review_errors:
        review_status = "FAIL"
    elif checks.get("review") == "pass":
        review_status = "PASS"
    else:
        review_status = "N/A"

    eff_require_attest = require_attestation or config.require_attestation
    if attest_errors:
        attest_status = "FAIL"
    elif eff_require_attest:
        attest_status = "PASS"
    else:
        attest_status = "OPTIONAL"

    sections: dict[str, Any] = {
        "risk": {
            "status": "FAIL" if risk_errors else "PASS",
            "floor_tier": floor_tier,
            "effective_tier": effective_tier,
            "errors": risk_errors,
        },
        "frozen_plan": {
            "status": frozen_status,
            "test_definitions": checks.get("frozen_tests", "n/a"),
            "dependencies": checks.get("frozen_dependencies", "n/a"),
            "rebound_dependencies": rebound_deps,
            "modified_dependencies": modified_deps,
            "errors": plan_errors,
        },
        "obligations": obligation_rows,
        "review": {
            "status": review_status,
            "verdict": checks.get("review_verdict"),
            "errors": review_errors,
        },
        "attestation": {
            "required": eff_require_attest,
            "status": attest_status,
            "errors": attest_errors,
        },
    }

    explain_data: dict[str, Any] = {
        "base_sha": acc_data.get("base_sha"),
        "head_sha": acc_data.get("head_sha"),
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "accepted": accepted,
        "sections": sections,
        "trust_chain": acc_data.get("trust_chain", {}),
        "next_actions": next_actions,
    }
    return CommandResult(
        command="explain",
        status="pass" if accepted else "fail",
        exit_code=EXIT_OK if accepted else EXIT_FAIL,
        data=explain_data,
        errors=tuple(errors),
    )


def format_explain_text(result: CommandResult) -> str:
    """Render a ``custos explain`` ``CommandResult`` as a human-readable report.

    Parameters
    ----------
    result : CommandResult
        Result returned by :func:`run_explain`.

    Returns
    -------
    str
        Multi-line structured text explanation suitable for terminals or PR comments.
    """
    data = result.data
    accepted = bool(data.get("accepted", False))
    verdict_label = "ACCEPTED" if accepted else "BLOCKED"
    effective_tier = data.get("effective_tier", "?")
    lines = [f"Acceptance: {verdict_label} (effective_tier={effective_tier})"]

    sections = data.get("sections", {})
    if isinstance(sections, dict):
        risk = sections.get("risk", {})
        if isinstance(risk, dict):
            lines.append("")
            lines.append("Risk:")
            lines.append(
                f"  {risk.get('status', 'PASS'):<5} floor={risk.get('floor_tier', '?')} "
                f"effective={risk.get('effective_tier', '?')}"
            )

        frozen = sections.get("frozen_plan", {})
        if isinstance(frozen, dict) and frozen.get("status") != "N/A":
            lines.append("")
            lines.append("Frozen plan:")
            lines.append(f"  {frozen.get('status', 'PASS'):<5} Frozen plan integrity")
            lines.extend(
                f"  FAIL  Fixture binding ({item.get('test')}: "
                f"{item.get('expected')} -> {item.get('observed')})"
                for item in frozen.get("rebound_dependencies", [])
            )
            lines.extend(
                f"  FAIL  Frozen dependency modified ({item.get('path')}::{item.get('symbol')})"
                for item in frozen.get("modified_dependencies", [])
            )
            lines.extend(
                f"  FAIL  {item.get('code')}: {item.get('message')}"
                for item in frozen.get("errors", [])
                if item.get("code")
                not in ("plan.frozen_dependency_rebound", "plan.frozen_dependency_modified")
            )

        obligations = sections.get("obligations", [])
        if isinstance(obligations, list) and obligations:
            lines.append("")
            lines.append("Obligations:")
            for ob in obligations:
                status = ob.get("status", "WAIT")
                label = ob.get("obligation", "")
                hint = ob.get("hint", "")
                suffix = f" -> {hint}" if hint else ""
                lines.append(f"  {status:<5} {label}{suffix}")

        review = sections.get("review", {})
        if isinstance(review, dict) and review.get("status") != "N/A":
            lines.append("")
            lines.append("Review:")
            lines.append(f"  {review.get('status', 'N/A'):<5} Independent review")
            lines.extend(
                f"  FAIL  {item.get('code')}: {item.get('message')}"
                for item in review.get("errors", [])
            )

        attest = sections.get("attestation", {})
        if isinstance(attest, dict) and (attest.get("required") or attest.get("errors")):
            lines.append("")
            lines.append("Attestation:")
            lines.append(f"  {attest.get('status', 'OPTIONAL'):<5} HMAC-SHA256 receipt signatures")
            lines.extend(
                f"  FAIL  {item.get('code')}: {item.get('message')}"
                for item in attest.get("errors", [])
            )

    trust_chain = data.get("trust_chain")
    if isinstance(trust_chain, dict) and trust_chain:
        lines.append("")
        lines.append("Trust chain:")
        plan_sha = trust_chain.get("plan_sha")
        head_sha = trust_chain.get("head_sha")
        if plan_sha:
            lines.append(f"  plan_sha: {str(plan_sha)[:12]}")
        if head_sha:
            lines.append(f"  head_sha: {str(head_sha)[:12]}")
        producers = trust_chain.get("receipt_producers") or []
        boundaries = trust_chain.get("trust_boundaries") or []
        if producers:
            lines.append(f"  receipt_producers: {', '.join(producers)}")
        if boundaries:
            lines.append(f"  trust_boundaries: {', '.join(boundaries)}")
        if trust_chain.get("reviewer_id"):
            lines.append(f"  reviewer_id: {trust_chain['reviewer_id']}")

    next_actions = data.get("next_actions", [])
    if isinstance(next_actions, list) and next_actions:
        lines.append("")
        lines.append("Next actions:")
        for idx, action in enumerate(next_actions, start=1):
            lines.append(f"  {idx}. {action}")

    return "\n".join(lines)


_TOOL_CUSTOS_SECTION_RE = re.compile(r"(?m)^\s*\[tool\.custos(?:\.|\])")


def _render_custos_toml(*, openspec: bool, profile: str) -> str:
    openspec_val = "true" if openspec else "false"
    return (
        "[tool.custos]\n"
        'runner = "pytest"\n'
        f"openspec = {openspec_val}\n"
        f'# default profile hint: "{profile}"\n'
        "\n"
        "[tool.custos.risk_floor]\n"
        '"README.md" = "R0"\n'
        '"docs/**" = "R0"\n'
        '"src/**" = "R2"\n'
        '"pyproject.toml" = "R4"\n'
    )


def run_init(
    repo_root: Path,
    *,
    profile: str = "pure",
    openspec: bool = False,
    sync_skills: bool = False,
    force: bool = False,
) -> CommandResult:
    """Scaffold ``[tool.custos]`` configuration in ``pyproject.toml`` idempotently.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    profile : str, default="pure"
        Default acceptance profile hint to include in generated comments.
    openspec : bool, default=False
        When ``True``, set ``openspec = true`` and ensure ``openspec/specs``
        and ``openspec/changes`` directories exist.
    sync_skills : bool, default=False
        When ``True``, sync bundled role skills into ``.agents/skills``.
    force : bool, default=False
        When ``True``, overwrite an existing ``[tool.custos]`` section or
        force-resync skills.

    Returns
    -------
    CommandResult
        Structured scaffolding summary with exit code ``0`` on success or ``2``
        on filesystem errors.
    """
    pyproject_path = repo_root / "pyproject.toml"
    snippet = _render_custos_toml(openspec=openspec, profile=profile)
    already_configured = False
    pyproject_updated = False

    try:
        if pyproject_path.is_file():
            existing = pyproject_path.read_text(encoding="utf-8")
            already_configured = _TOOL_CUSTOS_SECTION_RE.search(existing) is not None
            if not already_configured:
                sep = "\n\n" if existing and not existing.endswith("\n\n") else ""
                if existing.endswith("\n") and not existing.endswith("\n\n"):
                    sep = "\n"
                pyproject_path.write_text(f"{existing}{sep}{snippet}", encoding="utf-8")
                pyproject_updated = True
            elif force:
                match = _TOOL_CUSTOS_SECTION_RE.search(existing)
                prefix = existing[: match.start()].rstrip() if match is not None else ""
                new_text = f"{prefix}\n\n{snippet}" if prefix else snippet
                pyproject_path.write_text(new_text, encoding="utf-8")
                pyproject_updated = True
        else:
            minimal = (
                "[project]\n"
                f'name = "{repo_root.name}"\n'
                'version = "0.1.0"\n'
                'requires-python = ">=3.12"\n\n'
                f"{snippet}"
            )
            pyproject_path.write_text(minimal, encoding="utf-8")
            pyproject_updated = True

        created_dirs: list[str] = []
        if openspec:
            for rel in ("openspec/specs", "openspec/changes"):
                target = repo_root / rel
                if not target.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    created_dirs.append(rel)
    except OSError as exc:
        return CommandResult(
            command="init",
            status="error",
            exit_code=EXIT_ERROR,
            data={"pyproject": str(pyproject_path)},
            errors=({"code": "init.io_error", "message": str(exc)},),
        )

    data: dict[str, Any] = {
        "pyproject": str(pyproject_path),
        "pyproject_updated": pyproject_updated,
        "already_configured": already_configured,
        "openspec": openspec,
        "created_dirs": created_dirs,
    }
    if sync_skills:
        skills_res = run_skills_sync(repo_root, force=force)
        data["skills"] = skills_res.data
        if skills_res.exit_code != EXIT_OK:
            return CommandResult(
                command="init",
                status=skills_res.status,
                exit_code=skills_res.exit_code,
                data=data,
                errors=skills_res.errors,
            )

    return CommandResult(command="init", status="pass", exit_code=EXIT_OK, data=data)
