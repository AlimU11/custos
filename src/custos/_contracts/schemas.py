"""Strict zero-dependency schema validation for public custos contract documents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from custos._contracts.profiles import validate_profile_obligations
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult

VALID_TIERS: frozenset[str] = frozenset({"R0", "R1", "R2", "R3", "R4"})
VALID_REVIEW_VERDICTS: frozenset[str] = frozenset(
    {"approve", "approved", "request_changes", "reject", "rejected"}
)
VALID_RECEIPT_KINDS: frozenset[str] = frozenset({"verify", "mutate", "dual_run", "hygiene"})
VALID_RECEIPT_STATUSES: frozenset[str] = frozenset({"pass", "fail", "error"})

_ACCEPTANCE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "change",
        "profile",
        "extends",
        "default_tier",
        "minimum_tier",
        "risk_tier",
        "base_sha",
        "plan_sha",
        "expectations_sha",
        "checks",
        "obligations",
        "frozen_tests",
        "frozen_instances",
        "frozen_dependencies",
        "allow_empty_reason",
        "dimensions",
        "requirements",
        "red_phase",
        "description",
        "notes",
    }
)

_PROFILE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "profile",
        "extends",
        "default_tier",
        "minimum_tier",
        "checks",
        "obligations",
        "description",
        "notes",
    }
)

_REVIEW_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "verdict",
        "base_sha",
        "head_sha",
        "reviewer_id",
        "reviewer",
        "summary",
        "findings",
        "notes",
        "timestamp",
        "retired_tests",
        "retired_files",
        "reason",
    }
)

_RECEIPT_COMMON_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "kind",
        "base_sha",
        "head_sha",
        "status",
        "exit_code",
        "provenance",
        "attestation",
    }
)

_RECEIPT_KIND_KEYS: dict[str, frozenset[str]] = {
    "verify": frozenset({"stage", "effective_tier", "checks", "matrix"}),
    "mutate": frozenset({"suites", "counts", "results"}),
    "dual_run": frozenset({"trusted_version", "candidate_version", "scenarios", "allowed_diffs"}),
    "hygiene": frozenset({"checks", "violation_count"}),
}

_PROVENANCE_ALLOWED_KEYS: frozenset[str] = frozenset(
    {"custos_version", "producer", "ci_run_id", "profile", "trust_boundary", "actor"}
)
_ATTESTATION_ALLOWED_KEYS: frozenset[str] = frozenset({"scheme", "key_env", "digest"})

_SCENARIOS_TOP_KEYS: frozenset[str] = frozenset({"schema_version", "description", "scenarios"})
_SCENARIO_ENTRY_KEYS: frozenset[str] = frozenset({"id", "command", "expected", "description"})
_SCENARIO_EXPECTED_KEYS: frozenset[str] = frozenset({"exit_code", "error_codes"})


def _check_unknown_keys(
    doc: dict[str, Any],
    allowed: frozenset[str],
    *,
    context: str,
) -> list[dict[str, Any]]:
    return [
        {
            "code": "schema.unknown_key",
            "field": key,
            "context": context,
            "message": f"Unknown key {key!r} in {context}.",
        }
        for key in sorted(doc)
        if key not in allowed
    ]


def validate_acceptance_doc(doc: Any) -> list[dict[str, Any]]:
    """Validate an ``acceptance.yaml`` document (``schema_version`` 1 or 2).

    Parameters
    ----------
    doc : Any
        Parsed YAML mapping representing ``acceptance.yaml``.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``schema.*`` or ``profile.*`` errors; empty when valid.
    """
    if not isinstance(doc, dict):
        return [
            {
                "code": "schema.invalid_type",
                "field": "<root>",
                "message": "acceptance.yaml root must be a mapping.",
            }
        ]
    errors = _check_unknown_keys(doc, _ACCEPTANCE_ALLOWED_KEYS, context="acceptance")
    sv = doc.get("schema_version")
    if sv is not None and (isinstance(sv, bool) or sv not in (1, 2)):
        errors.append(
            {
                "code": "schema.invalid_value",
                "field": "schema_version",
                "message": f"Unsupported acceptance schema_version {sv!r}; expected 1 or 2.",
            }
        )
    for tier_key in ("default_tier", "minimum_tier", "risk_tier"):
        val = doc.get(tier_key)
        if val is not None and (not isinstance(val, str) or val not in VALID_TIERS):
            errors.append(
                {
                    "code": "schema.invalid_value",
                    "field": tier_key,
                    "message": f"Invalid {tier_key} {val!r}; expected one of R0-R4.",
                }
            )
    if "obligations" in doc and doc["obligations"] is not None:
        errors.extend(
            validate_profile_obligations(
                doc["obligations"], profile_name=str(doc.get("profile", "<acceptance>"))
            )
        )
    if "frozen_instances" in doc and not isinstance(doc["frozen_instances"], list):
        errors.append(
            {
                "code": "schema.invalid_type",
                "field": "frozen_instances",
                "message": "Field 'frozen_instances' must be a list of nodeid strings.",
            }
        )
    if "frozen_tests" in doc and not isinstance(doc["frozen_tests"], dict):
        errors.append(
            {
                "code": "schema.invalid_type",
                "field": "frozen_tests",
                "message": "Field 'frozen_tests' must be a mapping.",
            }
        )
    return errors


def validate_profile_doc(doc: Any, *, profile_name: str = "<profile>") -> list[dict[str, Any]]:
    """Validate a custom acceptance profile YAML document.

    Parameters
    ----------
    doc : Any
        Parsed YAML mapping representing a custom profile.
    profile_name : str, default="<profile>"
        Profile name used in diagnostic messages.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``schema.*`` or ``profile.*`` errors; empty when valid.
    """
    if not isinstance(doc, dict):
        return [
            {
                "code": "schema.invalid_type",
                "field": "<root>",
                "message": f"Profile '{profile_name}' root must be a mapping.",
            }
        ]
    errors = _check_unknown_keys(doc, _PROFILE_ALLOWED_KEYS, context=f"profile '{profile_name}'")
    for tier_key in ("default_tier", "minimum_tier"):
        val = doc.get(tier_key)
        if val is not None and (not isinstance(val, str) or val not in VALID_TIERS):
            errors.append(
                {
                    "code": "schema.invalid_value",
                    "field": tier_key,
                    "message": (
                        f"Profile '{profile_name}' invalid {tier_key} {val!r}; expected R0-R4."
                    ),
                }
            )
    if "checks" in doc and doc["checks"] is not None and not isinstance(doc["checks"], list):
        errors.append(
            {
                "code": "schema.invalid_type",
                "field": "checks",
                "message": f"Profile '{profile_name}' field 'checks' must be a list.",
            }
        )
    if "obligations" in doc and doc["obligations"] is not None:
        errors.extend(validate_profile_obligations(doc["obligations"], profile_name=profile_name))
    return errors


def validate_review_doc(doc: Any) -> list[dict[str, Any]]:
    """Validate a SHA-bound ``review.json`` verdict document.

    Parameters
    ----------
    doc : Any
        Parsed JSON mapping representing ``review.json``.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``schema.*`` errors; empty when valid.
    """
    if not isinstance(doc, dict):
        return [
            {
                "code": "schema.invalid_type",
                "field": "<root>",
                "message": "review.json root must be a JSON object.",
            }
        ]
    errors = _check_unknown_keys(doc, _REVIEW_ALLOWED_KEYS, context="review")
    for req in ("verdict", "base_sha", "head_sha"):
        if req not in doc:
            errors.append(
                {
                    "code": "schema.missing_field",
                    "field": req,
                    "message": f"review.json is missing required field '{req}'.",
                }
            )
    verdict = doc.get("verdict")
    if verdict is not None and (
        not isinstance(verdict, str) or verdict.lower() not in VALID_REVIEW_VERDICTS
    ):
        errors.append(
            {
                "code": "schema.invalid_value",
                "field": "verdict",
                "message": (
                    f"Invalid review verdict {verdict!r}; expected one of "
                    f"{sorted(VALID_REVIEW_VERDICTS)}."
                ),
            }
        )
    for sha_field in ("base_sha", "head_sha"):
        val = doc.get(sha_field)
        if val is not None and (not isinstance(val, str) or not val.strip()):
            errors.append(
                {
                    "code": "schema.invalid_type",
                    "field": sha_field,
                    "message": f"review.json field '{sha_field}' must be a non-empty string.",
                }
            )
    return errors


def validate_receipt_doc(doc: Any) -> list[dict[str, Any]]:
    """Validate a SHA-bound stage receipt JSON document.

    Parameters
    ----------
    doc : Any
        Parsed JSON mapping representing a stage receipt.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``schema.*`` errors; empty when valid.
    """
    if not isinstance(doc, dict):
        return [
            {
                "code": "schema.invalid_type",
                "field": "<root>",
                "message": "Stage receipt root must be a JSON object.",
            }
        ]
    errors: list[dict[str, Any]] = [
        {
            "code": "schema.missing_field",
            "field": req,
            "message": f"Stage receipt is missing required field '{req}'.",
        }
        for req in ("schema_version", "kind", "head_sha", "status", "exit_code")
        if req not in doc
    ]

    kind = doc.get("kind")
    if kind is not None and (not isinstance(kind, str) or kind not in VALID_RECEIPT_KINDS):
        errors.append(
            {
                "code": "schema.invalid_value",
                "field": "kind",
                "message": (
                    f"Invalid receipt kind {kind!r}; expected one of {sorted(VALID_RECEIPT_KINDS)}."
                ),
            }
        )
    allowed_keys = _RECEIPT_COMMON_KEYS | (
        _RECEIPT_KIND_KEYS[kind] if isinstance(kind, str) and kind in _RECEIPT_KIND_KEYS else set()
    )
    errors.extend(_check_unknown_keys(doc, allowed_keys, context=f"receipt ({kind})"))

    sv = doc.get("schema_version")
    if sv is not None and (isinstance(sv, bool) or sv != 1):
        errors.append(
            {
                "code": "schema.invalid_value",
                "field": "schema_version",
                "message": f"Unsupported receipt schema_version {sv!r}; expected 1.",
            }
        )
    status = doc.get("status")
    if status is not None and (not isinstance(status, str) or status not in VALID_RECEIPT_STATUSES):
        errors.append(
            {
                "code": "schema.invalid_value",
                "field": "status",
                "message": f"Invalid receipt status {status!r}; expected pass, fail, or error.",
            }
        )
    exit_code = doc.get("exit_code")
    if exit_code is not None and (isinstance(exit_code, bool) or not isinstance(exit_code, int)):
        errors.append(
            {
                "code": "schema.invalid_type",
                "field": "exit_code",
                "message": "Receipt field 'exit_code' must be an integer (0, 1, or 2).",
            }
        )

    prov = doc.get("provenance")
    if prov is not None:
        if not isinstance(prov, dict):
            errors.append(
                {
                    "code": "schema.invalid_type",
                    "field": "provenance",
                    "message": "Receipt field 'provenance' must be a JSON object.",
                }
            )
        else:
            errors.extend(
                _check_unknown_keys(prov, _PROVENANCE_ALLOWED_KEYS, context="receipt.provenance")
            )

    attest = doc.get("attestation")
    if attest is not None:
        if not isinstance(attest, dict):
            errors.append(
                {
                    "code": "schema.invalid_type",
                    "field": "attestation",
                    "message": "Receipt field 'attestation' must be a JSON object.",
                }
            )
        else:
            errors.extend(
                _check_unknown_keys(
                    attest, _ATTESTATION_ALLOWED_KEYS, context="receipt.attestation"
                )
            )
    return errors


def validate_scenarios_doc(doc: Any) -> list[dict[str, Any]]:
    """Validate a ``dual-run --scenarios-file`` YAML document.

    Parameters
    ----------
    doc : Any
        Parsed YAML mapping representing a dual-run scenarios file.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``schema.*`` errors; empty when valid.
    """
    if not isinstance(doc, dict):
        return [
            {
                "code": "schema.invalid_type",
                "field": "<root>",
                "message": "Scenarios file root must be a YAML mapping.",
            }
        ]
    errors = _check_unknown_keys(doc, _SCENARIOS_TOP_KEYS, context="scenarios file")
    raw_list = doc.get("scenarios")
    if not isinstance(raw_list, list):
        errors.append(
            {
                "code": "schema.missing_field" if "scenarios" not in doc else "schema.invalid_type",
                "field": "scenarios",
                "message": "Scenarios file requires a top-level 'scenarios' list.",
            }
        )
        return errors

    for idx, entry in enumerate(raw_list):
        ctx = f"scenarios[{idx}]"
        if not isinstance(entry, dict):
            errors.append(
                {
                    "code": "schema.invalid_type",
                    "field": ctx,
                    "message": f"{ctx} must be a mapping.",
                }
            )
            continue
        errors.extend(_check_unknown_keys(entry, _SCENARIO_ENTRY_KEYS, context=ctx))
        cmd = entry.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
            errors.append(
                {
                    "code": "schema.missing_field"
                    if "command" not in entry
                    else "schema.invalid_type",
                    "field": f"{ctx}.command",
                    "message": f"{ctx} requires a non-empty string 'command'.",
                }
            )
        expected = entry.get("expected")
        if expected is not None:
            if not isinstance(expected, dict):
                errors.append(
                    {
                        "code": "schema.invalid_type",
                        "field": f"{ctx}.expected",
                        "message": f"{ctx}.expected must be a mapping.",
                    }
                )
            else:
                errors.extend(
                    _check_unknown_keys(
                        expected, _SCENARIO_EXPECTED_KEYS, context=f"{ctx}.expected"
                    )
                )
                if "exit_code" in expected:
                    raw_ec = expected["exit_code"]
                    if isinstance(raw_ec, bool) or not isinstance(raw_ec, int):
                        errors.append(
                            {
                                "code": "schema.invalid_type",
                                "field": f"{ctx}.expected.exit_code",
                                "message": f"{ctx}.expected.exit_code must be an integer.",
                            }
                        )
                if "error_codes" in expected:
                    raw_codes = expected["error_codes"]
                    if not isinstance(raw_codes, list) or not all(
                        isinstance(c, str) and c.strip() for c in raw_codes
                    ):
                        errors.append(
                            {
                                "code": "schema.invalid_type",
                                "field": f"{ctx}.expected.error_codes",
                                "message": (
                                    f"{ctx}.expected.error_codes must be a list of strings."
                                ),
                            }
                        )
    return errors


def infer_contract_kind(doc: Any) -> str:
    """Infer the public contract kind for a parsed JSON/YAML document.

    Parameters
    ----------
    doc : Any
        Parsed contract document.

    Returns
    -------
    str
        One of ``"scenarios"``, ``"review"``, ``"receipt"``, ``"profile"``,
        or ``"acceptance"``.
    """
    if not isinstance(doc, dict):
        return "acceptance"
    if "scenarios" in doc and "kind" not in doc:
        return "scenarios"
    if "verdict" in doc:
        return "review"
    if doc.get("kind") in VALID_RECEIPT_KINDS:
        return "receipt"
    if "extends" in doc or (
        "profile" in doc
        and not any(k in doc for k in ("frozen_tests", "change", "base_sha", "expectations_sha"))
    ):
        return "profile"
    return "acceptance"


def run_validate(path_str: str, *, kind: str = "auto") -> CommandResult:
    """Validate a public ``custos`` contract document offline.

    Parameters
    ----------
    path_str : str
        Path to a JSON or YAML contract document.
    kind : str, default="auto"
        Document kind (``"auto"``, ``"acceptance"``, ``"profile"``, ``"review"``,
        ``"receipt"``, or ``"scenarios"``).

    Returns
    -------
    CommandResult
        Structured validation outcome with exit code ``0`` when valid, ``1`` on
        schema violations, and ``2`` on missing or unparseable files.
    """
    target = Path(path_str)
    if not target.is_file():
        return CommandResult(
            command="validate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"path": str(target), "valid": False},
            errors=(
                {
                    "code": "schema.file_missing",
                    "message": f"Contract file not found: {target}",
                },
            ),
        )

    try:
        raw_text = target.read_text(encoding="utf-8")
        is_json = target.suffix.lower() == ".json"
        doc = json.loads(raw_text) if is_json else yaml.safe_load(raw_text)
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as exc:
        return CommandResult(
            command="validate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"path": str(target), "valid": False},
            errors=(
                {
                    "code": "schema.parse_error",
                    "message": f"Failed to parse contract file {target}: {exc}",
                },
            ),
        )

    resolved_kind = infer_contract_kind(doc) if kind == "auto" else kind
    if resolved_kind == "acceptance":
        errors = validate_acceptance_doc(doc)
    elif resolved_kind == "profile":
        errors = validate_profile_doc(doc, profile_name=target.stem)
    elif resolved_kind == "review":
        errors = validate_review_doc(doc)
    elif resolved_kind == "receipt":
        errors = validate_receipt_doc(doc)
    elif resolved_kind == "scenarios":
        errors = validate_scenarios_doc(doc)
    else:
        return CommandResult(
            command="validate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"path": str(target), "kind": resolved_kind, "valid": False},
            errors=(
                {
                    "code": "schema.unknown_kind",
                    "message": f"Unsupported contract kind: {resolved_kind!r}.",
                },
            ),
        )

    valid = not errors
    return CommandResult(
        command="validate",
        status="pass" if valid else "fail",
        exit_code=EXIT_OK if valid else EXIT_FAIL,
        data={"path": str(target), "kind": resolved_kind, "valid": valid},
        errors=tuple(errors),
    )
