"""SHA-bound stage receipt I/O, HMAC-SHA256 attestation, and review verdict validation."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from custos import __version__
from custos._git import GitError, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult

if TYPE_CHECKING:
    from collections.abc import Sequence

    from custos.config import CustosConfig

DEFAULT_ATTESTATION_KEY_ENV = "CUSTOS_ATTESTATION_KEY"


def sanitized_subprocess_env(
    *,
    extra: dict[str, str] | None = None,
    key_env: str | None = None,
) -> dict[str, str]:
    """Return a copy of ``os.environ`` stripped of receipt attestation signing keys.

    Parameters
    ----------
    extra : dict[str, str] or None, default=None
        Optional environment variables to set in the returned mapping.
    key_env : str or None, default=None
        Optional custom attestation key environment variable name to strip
        in addition to ``CUSTOS_ATTESTATION_KEY``.

    Returns
    -------
    dict[str, str]
        Sanitized environment dictionary safe to pass to candidate subprocesses.
    """
    env = dict(os.environ)
    env.pop(DEFAULT_ATTESTATION_KEY_ENV, None)
    if key_env:
        env.pop(key_env, None)
    if extra:
        env.update(extra)
    return env


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize a dictionary as compact deterministic UTF-8 JSON bytes."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_receipt_provenance(
    *,
    profile: str | None = None,
    trust_boundary: str | None = None,
) -> dict[str, Any]:
    """Build lightweight execution provenance metadata for a stage receipt.

    Parameters
    ----------
    profile : str or None, default=None
        Optional acceptance profile name associated with the receipt.
    trust_boundary : str or None, default=None
        Optional attestation boundary marker (e.g. ``"inline"`` or
        ``"isolated_attestation"``).

    Returns
    -------
    dict[str, Any]
        Provenance dictionary containing ``custos_version``, ``producer``,
        and optional ``ci_run_id``, ``profile``, ``trust_boundary``, and ``actor``.
    """
    is_ci = (
        os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
        or os.environ.get("CI", "").lower() == "true"
    )
    provenance: dict[str, Any] = {
        "custos_version": __version__,
        "producer": "ci" if is_ci else "local",
    }
    ci_run_id = os.environ.get("GITHUB_RUN_ID")
    if ci_run_id:
        provenance["ci_run_id"] = ci_run_id
    actor = os.environ.get("GITHUB_ACTOR")
    if actor:
        provenance["actor"] = actor
    if profile:
        provenance["profile"] = profile
    if trust_boundary:
        provenance["trust_boundary"] = trust_boundary
    return provenance


def sign_receipt_payload(
    payload: dict[str, Any],
    *,
    key_env: str = DEFAULT_ATTESTATION_KEY_ENV,
) -> dict[str, Any]:
    """Attach an HMAC-SHA256 ``attestation`` block when ``key_env`` is set in the environment.

    Parameters
    ----------
    payload : dict[str, Any]
        Receipt payload dictionary (any existing ``attestation`` key is ignored).
    key_env : str, default="CUSTOS_ATTESTATION_KEY"
        Environment variable name holding the signing secret.

    Returns
    -------
    dict[str, Any]
        Shallow copy of ``payload`` with ``attestation`` attached if ``key_env`` is set.
    """
    base_payload = {k: v for k, v in payload.items() if k != "attestation"}
    secret = os.environ.get(key_env)
    if not secret:
        return base_payload
    digest = hmac.new(
        secret.encode("utf-8"),
        _canonical_json_bytes(base_payload),
        hashlib.sha256,
    ).hexdigest()
    signed = dict(base_payload)
    signed["attestation"] = {
        "scheme": "hmac-sha256",
        "key_env": key_env,
        "digest": digest,
    }
    return signed


def verify_receipt_attestation(
    doc: dict[str, Any],
    *,
    receipt_path: str,
    key_env: str = DEFAULT_ATTESTATION_KEY_ENV,
) -> tuple[list[dict[str, Any]], bool]:
    """Verify the HMAC-SHA256 attestation block on a receipt dictionary.

    Parameters
    ----------
    doc : dict[str, Any]
        Parsed JSON receipt dictionary.
    receipt_path : str
        Human-readable receipt file path for diagnostics.
    key_env : str, default="CUSTOS_ATTESTATION_KEY"
        Environment variable name holding the verification secret.

    Returns
    -------
    tuple[list[dict[str, Any]], bool]
        ``(errors, is_tool_error)`` where ``is_tool_error`` is ``True`` if the
        configured key environment variable is unset.
    """
    secret = os.environ.get(key_env)
    if not secret:
        return (
            [
                {
                    "code": "accept.attestation_key_missing",
                    "receipt": receipt_path,
                    "key_env": key_env,
                    "message": (
                        f"Receipt attestation requires environment variable '{key_env}' to be set."
                    ),
                }
            ],
            True,
        )

    att = doc.get("attestation")
    if att is None:
        return (
            [
                {
                    "code": "accept.attestation_missing",
                    "receipt": receipt_path,
                    "message": f"Receipt {receipt_path} is missing a required attestation block.",
                }
            ],
            False,
        )

    if (
        not isinstance(att, dict)
        or att.get("scheme") != "hmac-sha256"
        or not isinstance(att.get("digest"), str)
    ):
        return (
            [
                {
                    "code": "accept.attestation_invalid",
                    "receipt": receipt_path,
                    "message": f"Receipt {receipt_path} has a malformed attestation block.",
                }
            ],
            False,
        )

    base_payload = {k: v for k, v in doc.items() if k != "attestation"}
    expected_digest = hmac.new(
        secret.encode("utf-8"),
        _canonical_json_bytes(base_payload),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_digest, att["digest"]):
        return (
            [
                {
                    "code": "accept.attestation_invalid",
                    "receipt": receipt_path,
                    "message": (
                        f"Receipt {receipt_path} failed HMAC-SHA256 attestation verification."
                    ),
                }
            ],
            False,
        )
    return [], False


def write_receipt_file(
    path_str: str,
    payload: dict[str, Any],
    *,
    key_env: str = DEFAULT_ATTESTATION_KEY_ENV,
    profile: str | None = None,
) -> Path:
    """Write a compact deterministic JSON receipt with provenance and optional attestation.

    Parameters
    ----------
    path_str : str
        Destination file path (parent directories are created automatically).
    payload : dict[str, Any]
        JSON-serializable receipt payload.
    key_env : str, default="CUSTOS_ATTESTATION_KEY"
        Environment variable name checked for optional HMAC-SHA256 signing.
    profile : str or None, default=None
        Optional acceptance profile name recorded under ``provenance``.

    Returns
    -------
    Path
        Written receipt path.
    """
    enriched = dict(payload)
    has_secret = bool(os.environ.get(key_env))
    if "provenance" not in enriched:
        enriched["provenance"] = build_receipt_provenance(
            profile=profile,
            trust_boundary="inline" if has_secret else None,
        )
    elif has_secret and isinstance(enriched["provenance"], dict):
        prov_copy = dict(enriched["provenance"])
        prov_copy.setdefault("trust_boundary", "inline")
        enriched["provenance"] = prov_copy
    signed = sign_receipt_payload(enriched, key_env=key_env)
    receipt_path = Path(path_str)
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(
        json.dumps(signed, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return receipt_path


def run_attest(
    repo_root: Path,
    config: CustosConfig,
    *,
    receipt_path: str,
    output_path: str | None = None,
    base: str | None = None,
    head: str = "HEAD",
    attestation_key_env: str | None = None,
) -> CommandResult:
    """Validate and HMAC-SHA256 sign an unsigned receipt in an isolated trust boundary.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory (must be clean).
    config : CustosConfig
        Loaded ``custos`` configuration.
    receipt_path : str
        Path to an existing stage receipt JSON file.
    output_path : str or None, default=None
        Optional destination path for the signed receipt; overwrites ``receipt_path``
        when omitted.
    base : str or None, default=None
        Optional base Git revision verified against ``receipt.base_sha``.
    head : str, default="HEAD"
        Target Git revision verified against ``receipt.head_sha``.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 signing key.

    Returns
    -------
    CommandResult
        Structured attestation result with exit code ``0`` (signed), ``1``
        (schema or SHA mismatch), or ``2`` (dirty checkout, unreadable receipt,
        or missing signing key).
    """
    from custos._contracts.schemas import validate_receipt_doc  # noqa: PLC0415

    key_env = attestation_key_env or config.attestation_key_env
    try:
        require_clean_checkout(repo_root)
        head_sha = resolve_rev(repo_root, head)
        base_sha = resolve_rev(repo_root, base) if base is not None else None
    except GitError as exc:
        return CommandResult(
            command="attest",
            status="error",
            exit_code=EXIT_ERROR,
            data={"receipt": receipt_path},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    src = Path(receipt_path)
    if not src.is_file():
        return CommandResult(
            command="attest",
            status="error",
            exit_code=EXIT_ERROR,
            data={"receipt": str(src)},
            errors=(
                {"code": "attest.receipt_missing", "message": f"Receipt file not found: {src}"},
            ),
        )
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return CommandResult(
            command="attest",
            status="error",
            exit_code=EXIT_ERROR,
            data={"receipt": str(src)},
            errors=({"code": "attest.receipt_invalid", "message": str(exc)},),
        )

    if not os.environ.get(key_env):
        return CommandResult(
            command="attest",
            status="error",
            exit_code=EXIT_ERROR,
            data={"receipt": str(src), "key_env": key_env},
            errors=(
                {
                    "code": "attest.key_missing",
                    "key_env": key_env,
                    "message": (
                        f"Receipt attestation requires environment variable '{key_env}' to be set."
                    ),
                },
            ),
        )

    schema_errors = validate_receipt_doc(doc)
    if schema_errors:
        return CommandResult(
            command="attest",
            status="fail",
            exit_code=EXIT_FAIL,
            data={"receipt": str(src)},
            errors=tuple(schema_errors),
        )

    kind = doc.get("kind")
    rcpt_head = doc.get("head_sha")
    rcpt_base = doc.get("base_sha")
    base_mismatch = False
    if base_sha is not None:
        requires_base = kind in ("verify", "dual_run")
        base_mismatch = (rcpt_base != base_sha) if requires_base else (
            rcpt_base is not None and rcpt_base != base_sha
        )
    if rcpt_head != head_sha or base_mismatch:
        return CommandResult(
            command="attest",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "receipt": str(src),
                "head_sha": head_sha,
                "base_sha": base_sha,
                "receipt_head_sha": rcpt_head,
                "receipt_base_sha": rcpt_base,
            },
            errors=(
                {
                    "code": "attest.sha_mismatch",
                    "receipt": str(src),
                    "message": (
                        f"Receipt {src} SHAs (base={rcpt_base}, head={rcpt_head}) do not match "
                        f"clean checkout (base={base_sha}, head={head_sha})."
                    ),
                },
            ),
        )

    updated = {k: v for k, v in doc.items() if k != "attestation"}
    existing_prov = updated.get("provenance")
    prov = (
        dict(existing_prov)
        if isinstance(existing_prov, dict)
        else build_receipt_provenance()
    )
    prov["trust_boundary"] = "isolated_attestation"
    actor = os.environ.get("GITHUB_ACTOR")
    if actor:
        prov["actor"] = actor
    updated["provenance"] = prov

    signed = sign_receipt_payload(updated, key_env=key_env)
    dest = Path(output_path) if output_path is not None else src
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(signed, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return CommandResult(
        command="attest",
        status="pass",
        exit_code=EXIT_OK,
        data={
            "receipt": str(dest),
            "kind": kind,
            "base_sha": rcpt_base,
            "head_sha": head_sha,
            "key_env": key_env,
            "trust_boundary": "isolated_attestation",
        },
    )


def collect_receipt_files(
    receipt_paths: Sequence[str],
    receipt_dir: str | None,
) -> list[Path]:
    """Collect explicit receipt file paths and any ``*.json`` files in ``receipt_dir``.

    Parameters
    ----------
    receipt_paths : Sequence[str]
        Explicit receipt file paths.
    receipt_dir : str or None
        Optional directory scanned for ``*.json`` files.

    Returns
    -------
    list[Path]
        Ordered list of candidate receipt file paths.
    """
    files = [Path(p) for p in receipt_paths]
    if receipt_dir is not None:
        rdir = Path(receipt_dir)
        if rdir.is_dir():
            files.extend(sorted(rdir.glob("*.json")))
    return files


def verify_review_verdict(
    review_path: str | None,
    *,
    base_sha: str,
    head_sha: str,
    enforce_independence: bool = False,
    commit_identities: set[str] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool]:
    """Validate SHA-bound ``review.json`` for ``R3+`` verification.

    Parameters
    ----------
    review_path : str or None
        Path to the JSON review verdict file.
    base_sha : str
        Expected ``BASE`` commit SHA.
    head_sha : str
        Expected ``HEAD`` commit SHA.
    enforce_independence : bool, default=False
        When ``True``, require ``reviewer_id`` to be present and distinct from
        all ``commit_identities`` in ``BASE..HEAD``.
    commit_identities : set[str] or None, default=None
        Lowercased commit author/committer names and emails in ``BASE..HEAD``.

    Returns
    -------
    tuple[dict[str, Any] | None, list[dict[str, Any]], bool]
        ``(parsed_review, errors, is_tool_error)``.
    """
    if not review_path:
        return (
            None,
            [
                {
                    "code": "review.missing",
                    "message": (
                        "R3+ verification requires --review pointing to a SHA-bound review.json."
                    ),
                }
            ],
            False,
        )

    path = Path(review_path)
    if not path.is_file():
        return (
            None,
            [{"code": "review.invalid", "message": f"Review file not found: {path}"}],
            True,
        )

    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (
            None,
            [{"code": "review.invalid", "message": f"Failed to parse review file {path}: {exc}"}],
            True,
        )

    if not isinstance(doc, dict):
        return (
            None,
            [{"code": "review.invalid", "message": "Review JSON must be an object."}],
            True,
        )

    errors: list[dict[str, Any]] = []
    if doc.get("base_sha") != base_sha or doc.get("reviewed_sha") != head_sha:
        errors.append(
            {
                "code": "review.sha_mismatch",
                "message": (
                    f"review.json SHAs (base={doc.get('base_sha')}, "
                    f"reviewed={doc.get('reviewed_sha')}) "
                    f"do not match verified range ({base_sha}..{head_sha})."
                ),
            }
        )
    if doc.get("verdict") != "pass":
        errors.append(
            {
                "code": "review.not_passed",
                "message": f"review.json verdict must be 'pass', got {doc.get('verdict')!r}.",
            }
        )
    if enforce_independence:
        reviewer_id = doc.get("reviewer_id")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip():
            errors.append(
                {
                    "code": "review.reviewer_missing",
                    "message": (
                        "review.json must declare a non-empty 'reviewer_id' when "
                        "reviewer independence is enforced."
                    ),
                }
            )
        elif commit_identities and reviewer_id.strip().lower() in commit_identities:
            errors.append(
                {
                    "code": "review.self_approval_forbidden",
                    "reviewer_id": reviewer_id,
                    "message": (
                        f"Reviewer '{reviewer_id}' matches a commit author or committer "
                        "in BASE..HEAD; independent review is required."
                    ),
                }
            )
    return doc, errors, False
