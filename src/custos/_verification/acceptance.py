"""Unified SHA-bound change acceptance across R0-R4 obligations."""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, Any

import yaml

from custos._contracts.profiles import validate_profile_obligations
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
    resolve_trusted_frozen_inventory,
)
from custos._verification.receipts import (
    collect_receipt_files,
    verify_receipt_attestation,
    verify_review_verdict,
)
from custos.config import (
    CustosConfig,
    RiskDowngradeError,
    max_tier,
    resolve_effective_tier,
    tier_rank,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_TIER_R2_RANK = 2
_TIER_R3_RANK = 3
_TIER_R4_RANK = 4

_PROFILE_EVIDENCE_MAP: dict[str, str] = {
    "test": "stage:local",
    "stand": "stage:stand",
    "mutate": "mutate",
    "matrix": "matrix",
    "examples": "examples",
    "review": "review",
    "dual_run": "dual_run",
}


def run_accept(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str | None = None,
    base: str,
    head: str = "HEAD",
    frozen: str | None = None,
    review_path: str | None = None,
    declared_tier: str | None = None,
    receipt_paths: Sequence[str] = (),
    receipt_dir: str | None = None,
    require_attestation: bool = False,
    attestation_key_env: str | None = None,
    enforce_independent_review: bool = False,
) -> CommandResult:
    """Verify all SHA-bound obligations for a change across ``base..head`` and emit final verdict.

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
        Optional ``PLAN`` commit SHA for frozen test verification.
    review_path : str or None, default=None
        Path to SHA-bound ``review.json`` required for ``R3+``.
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier.
    receipt_paths : Sequence[str], default=()
        Explicit paths to SHA-bound JSON stage receipts.
    receipt_dir : str or None, default=None
        Optional directory containing ``*.json`` stage receipts.
    require_attestation : bool, default=False
        When ``True``, require valid HMAC-SHA256 attestation on every stage receipt.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 verification key.
    enforce_independent_review : bool, default=False
        When ``True``, enforce that ``review.json`` ``reviewer_id`` differs from
        all commit authors and committers in ``base..head``.

    Returns
    -------
    CommandResult
        Structured acceptance verdict with ``accepted: true|false`` and exit
        code ``0``, ``1``, or ``2``.
    """
    enforce_att = require_attestation or config.require_attestation
    key_env = attestation_key_env or config.attestation_key_env
    enforce_indep = enforce_independent_review or config.enforce_reviewer_independence

    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changed = list_changed_files(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="accept",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    if enforce_att and not os.environ.get(key_env):
        return CommandResult(
            command="accept",
            status="error",
            exit_code=EXIT_ERROR,
            data={"base_sha": base_sha, "head_sha": head_sha, "accepted": False},
            errors=(
                {
                    "code": "accept.attestation_key_missing",
                    "key_env": key_env,
                    "message": (
                        f"Receipt attestation requires environment variable '{key_env}' to be set."
                    ),
                },
            ),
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
                    command="accept",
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
            command="accept",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "frozen_tier": frozen_tier,
                "declared_tier": declared_tier,
                "accepted": False,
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
            command="accept",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "base_sha": base_sha,
                "head_sha": head_sha,
                "floor_tier": exc.floor,
                "declared_tier": exc.declared,
                "accepted": False,
            },
            errors=({"code": exc.code, "message": str(exc)},),
        )

    rank = tier_rank(effective_tier)
    errors: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    trusted_acc: dict[str, Any] | None = acceptance_doc
    plan_sha: str | None = None
    reviewer_id: str | None = None
    receipt_producers: set[str] = set()
    trust_boundaries: set[str] = set()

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
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "accepted": False,
                },
                errors=tuple(plan_errors),
            )
        errors.extend(plan_errors)
        trusted_acc, acc_tamper_errors = resolve_trusted_acceptance_doc(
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
                        "R2+ acceptance requires a frozen PLAN (acceptance.yaml or --frozen SHA)."
                    ),
                }
            )
        else:
            freeze_violations = check_frozen_tests(
                repo_root, head_sha, frozen_inventory, plan_sha=plan_sha
            )
            checks["frozen_tests"] = (
                "fail" if freeze_violations or plan_errors or acc_tamper_errors else "pass"
            )
            errors.extend(freeze_violations)
            raw_frozen_deps = (
                trusted_acc.get("frozen_dependencies") if trusted_acc is not None else None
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

    profile_obligations: list[tuple[str, str]] = []
    raw_profile_obs = trusted_acc.get("obligations") if isinstance(trusted_acc, dict) else None
    if raw_profile_obs is not None:
        prof_name = (
            str(trusted_acc.get("profile", "<plan>"))
            if isinstance(trusted_acc, dict)
            else "<plan>"
        )
        prof_obs_errors = validate_profile_obligations(raw_profile_obs, profile_name=prof_name)
        if prof_obs_errors:
            checks["profile_obligations"] = "fail"
            errors.extend(prof_obs_errors)
        elif isinstance(raw_profile_obs, list):
            for entry in raw_profile_obs:
                oid = str(entry["id"]).strip()
                ev_kind = str(entry["evidence"])
                if ev_kind in _PROFILE_EVIDENCE_MAP:
                    profile_obligations.append((oid, ev_kind))

    profile_requires_review = any(ev == "review" for _oid, ev in profile_obligations)
    satisfied: set[str] = set()

    if rank >= _TIER_R3_RANK or (profile_requires_review and review_path is not None):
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
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                    "effective_tier": effective_tier,
                    "accepted": False,
                },
                errors=tuple(review_errors),
            )
        errors.extend(review_errors)
        if review_doc is not None:
            checks["review_verdict"] = review_doc.get("verdict")
            raw_reviewer = review_doc.get("reviewer_id")
            if isinstance(raw_reviewer, str) and raw_reviewer.strip():
                reviewer_id = raw_reviewer.strip()
        if not review_errors:
            satisfied.add("review")

    for rpath in collect_receipt_files(receipt_paths, receipt_dir):
        if not rpath.is_file():
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={"receipt": str(rpath), "accepted": False},
                errors=(
                    {
                        "code": "accept.receipt_missing",
                        "message": f"Receipt file not found: {rpath}",
                    },
                ),
            )
        try:
            doc = json.loads(rpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return CommandResult(
                command="accept",
                status="error",
                exit_code=EXIT_ERROR,
                data={"receipt": str(rpath), "accepted": False},
                errors=({"code": "accept.receipt_invalid", "message": str(exc)},),
            )
        if not isinstance(doc, dict):
            errors.append(
                {
                    "code": "accept.receipt_invalid",
                    "message": f"Receipt must be a JSON object: {rpath}",
                }
            )
            continue

        if enforce_att:
            att_errors, att_tool_err = verify_receipt_attestation(
                doc, receipt_path=str(rpath), key_env=key_env
            )
            if att_tool_err:
                return CommandResult(
                    command="accept",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={"receipt": str(rpath), "accepted": False},
                    errors=tuple(att_errors),
                )
            if att_errors:
                errors.extend(att_errors)
                continue

        kind = doc.get("kind")
        rcpt_head = doc.get("head_sha")
        rcpt_base = doc.get("base_sha")
        requires_base = kind in ("verify", "dual_run")
        base_mismatch = (rcpt_base != base_sha) if requires_base else (
            rcpt_base is not None and rcpt_base != base_sha
        )
        if rcpt_head != head_sha or base_mismatch:
            errors.append(
                {
                    "code": "accept.receipt_sha_mismatch",
                    "receipt": str(rpath),
                    "message": (
                        f"Receipt {rpath} SHA does not match BASE..HEAD "
                        f"({base_sha[:8]}..{head_sha[:8]})."
                    ),
                }
            )
            continue

        if doc.get("status") != "pass" or doc.get("exit_code") != EXIT_OK:
            errors.append(
                {
                    "code": "accept.receipt_failed",
                    "receipt": str(rpath),
                    "message": f"Receipt {rpath} did not pass (status={doc.get('status')!r}).",
                }
            )
            continue

        prov = doc.get("provenance")
        if isinstance(prov, dict):
            raw_producer = prov.get("producer")
            if isinstance(raw_producer, str) and raw_producer:
                receipt_producers.add(raw_producer)
            raw_boundary = prov.get("trust_boundary")
            if isinstance(raw_boundary, str) and raw_boundary:
                trust_boundaries.add(raw_boundary)
            elif doc.get("attestation") is not None:
                trust_boundaries.add("inline")
            else:
                trust_boundaries.add("unsigned")
        elif doc.get("attestation") is not None:
            trust_boundaries.add("inline")
        else:
            trust_boundaries.add("unsigned")

        if kind == "verify":
            rcpt_tier = doc.get("effective_tier")
            min_verify_rank = min(rank, _TIER_R3_RANK)
            if isinstance(rcpt_tier, str) and tier_rank(rcpt_tier) < min_verify_rank:
                errors.append(
                    {
                        "code": "accept.receipt_tier_insufficient",
                        "receipt": str(rpath),
                        "receipt_tier": rcpt_tier,
                        "required_tier": effective_tier,
                        "message": (
                            f"Verify receipt {rpath} effective_tier ({rcpt_tier}) is below "
                            f"required tier {effective_tier}."
                        ),
                    }
                )
                continue
            rcpt_stage = doc.get("stage")
            if rcpt_stage == "local":
                satisfied.add("stage:local")
            elif rcpt_stage == "stand":
                satisfied.add("stage:stand")
            elif rcpt_stage == "all":
                satisfied.add("stage:local")
                satisfied.add("stage:stand")
            rcpt_checks = doc.get("checks")
            if isinstance(rcpt_checks, dict) and rcpt_checks.get("matrix") == "pass":
                satisfied.add("matrix")
        elif kind == "mutate":
            satisfied.add("mutate")
        elif kind == "dual_run":
            satisfied.add("dual_run")
        elif kind == "hygiene":
            satisfied.add("hygiene")
            rcpt_checks = doc.get("checks")
            if isinstance(rcpt_checks, dict) and rcpt_checks.get("examples") == "pass":
                satisfied.add("examples")

    required_obligations: list[str] = []
    if rank >= 1:
        required_obligations.append("stage:local")
    if rank >= _TIER_R3_RANK:
        required_obligations.extend(["stage:stand", "mutate"])
    if rank >= _TIER_R4_RANK:
        required_obligations.append("dual_run")
    for oid, ev_kind in profile_obligations:
        ob_label = f"profile:{oid} ({ev_kind})"
        required_obligations.append(ob_label)
        if _PROFILE_EVIDENCE_MAP[ev_kind] in satisfied:
            satisfied.add(ob_label)

    missing_obligations = [ob for ob in required_obligations if ob not in satisfied]
    errors.extend(
        {
            "code": "accept.missing_obligation",
            "obligation": ob,
            "message": (
                f"Missing passing SHA-bound receipt for required {effective_tier} "
                f"obligation '{ob}'."
            ),
        }
        for ob in missing_obligations
    )

    accepted = not errors
    trust_chain: dict[str, Any] = {
        "plan_sha": plan_sha,
        "head_sha": head_sha,
        "receipt_producers": sorted(receipt_producers),
        "trust_boundaries": sorted(trust_boundaries),
        "reviewer_id": reviewer_id,
    }
    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "floor_tier": floor_tier,
        "effective_tier": effective_tier,
        "accepted": accepted,
        "required_obligations": required_obligations,
        "satisfied_obligations": sorted(satisfied),
        "missing_obligations": missing_obligations,
        "checks": checks,
        "trust_chain": trust_chain,
    }
    if not accepted:
        return CommandResult(
            command="accept",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    return CommandResult(command="accept", status="pass", exit_code=EXIT_OK, data=data)
