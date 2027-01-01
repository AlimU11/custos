"""SHA-bound stage receipt I/O and review verdict validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence


def write_receipt_file(path_str: str, payload: dict[str, Any]) -> Path:
    """Write a compact deterministic JSON receipt to ``path_str``.

    Parameters
    ----------
    path_str : str
        Destination file path (parent directories are created automatically).
    payload : dict[str, Any]
        JSON-serializable receipt payload.

    Returns
    -------
    Path
        Written receipt path.
    """
    receipt_path = Path(path_str)
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(
        json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return receipt_path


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
    return doc, errors, False
