"""Standard library ``unittest`` runner adapter."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

from custos._verification.receipts import sanitized_subprocess_env

if TYPE_CHECKING:
    from pathlib import Path


def run_unittest(
    repo_root: Path,
    python_exe: Path,
    *,
    attestation_key_env: str | None = None,
) -> tuple[bool, str]:
    """Execute ``python -m unittest discover -s tests`` in ``repo_root``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    python_exe : Path
        Resolved Python interpreter used to invoke ``unittest``.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from the child process.

    Returns
    -------
    tuple[bool, str]
        ``(passed, combined_output)``.
    """
    env = sanitized_subprocess_env(
        extra={"PYTHONDONTWRITEBYTECODE": "1"},
        key_env=attestation_key_env,
    )
    cmd = [str(python_exe), "-m", "unittest", "discover", "-s", "tests"]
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
    output = (proc.stdout + "\n" + proc.stderr).strip()
    return proc.returncode == 0, output
