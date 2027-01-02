"""Internal Git subprocess helpers for revision-bound custos commands."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    """Error raised when a Git command fails or violates a repository precondition.

    Attributes
    ----------
    code : str
        Machine-readable error code (for example ``"git.dirty_checkout"``).
    """

    def __init__(self, message: str, *, code: str = "git.error") -> None:
        """Initialize a Git error.

        Parameters
        ----------
        message : str
            Human-readable error description.
        code : str, default="git.error"
            Stable error code for CLI JSON output.
        """
        super().__init__(message)
        self.code = code


def run_git(repo_root: Path, *args: str) -> str:
    """Execute a Git command inside ``repo_root`` and return stdout.

    Parameters
    ----------
    repo_root : Path
        Working directory for the Git subprocess.
    *args : str
        Git subcommand and arguments.

    Returns
    -------
    str
        Captured standard output from Git.

    Raises
    ------
    GitError
        If Git is unavailable or exits with a non-zero status.
    """
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise GitError(f"Failed to invoke git: {exc}", code="git.unavailable") from exc

    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip()
        raise GitError(f"git {' '.join(args)} failed: {stderr}", code="git.command_failed")
    return proc.stdout


def repo_toplevel(repo_root: Path) -> Path:
    """Return the canonical Git working tree root for ``repo_root``.

    Parameters
    ----------
    repo_root : Path
        Directory inside a Git repository.

    Returns
    -------
    Path
        Resolved top-level repository path.
    """
    return Path(run_git(repo_root, "rev-parse", "--show-toplevel").strip()).resolve()


def require_clean_checkout(repo_root: Path) -> None:
    """Assert that ``repo_root`` has no uncommitted or untracked changes.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.

    Raises
    ------
    GitError
        With code ``"git.dirty_checkout"`` when the working tree is dirty.
    """
    status = run_git(repo_root, "status", "--porcelain")
    if status.strip():
        raise GitError(
            "Git working tree has uncommitted or untracked changes.",
            code="git.dirty_checkout",
        )


def resolve_rev(repo_root: Path, rev: str) -> str:
    """Resolve a Git revision expression into a full 40-character commit SHA.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    rev : str
        Branch name, tag, SHA, or revision expression.

    Returns
    -------
    str
        Full commit SHA string.

    Raises
    ------
    GitError
        With code ``"git.invalid_revision"`` if ``rev`` cannot be resolved.
    """
    try:
        return run_git(repo_root, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()
    except GitError as exc:
        raise GitError(f"Unknown Git revision: {rev}", code="git.invalid_revision") from exc


def is_ancestor(repo_root: Path, ancestor: str, descendant: str) -> bool:
    """Return True if ``ancestor`` is a Git ancestor of (or equal to) ``descendant``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    ancestor : str
        Candidate ancestor commit SHA or revision.
    descendant : str
        Candidate descendant commit SHA or revision.

    Returns
    -------
    bool
        ``True`` if ``ancestor`` is reachable from ``descendant``; ``False`` otherwise.

    Raises
    ------
    GitError
        If Git cannot be invoked or exits with an unexpected error status.
    """
    try:
        proc = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise GitError(f"Failed to invoke git: {exc}", code="git.unavailable") from exc

    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    stderr = proc.stderr.strip() or proc.stdout.strip()
    raise GitError(
        f"git merge-base --is-ancestor {ancestor} {descendant} failed: {stderr}",
        code="git.command_failed",
    )


def list_changed_files(repo_root: Path, base: str, head: str = "HEAD") -> list[str]:
    """List relative paths changed between ``base`` and ``head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    base : str
        Base commit revision.
    head : str, default="HEAD"
        Target commit revision.

    Returns
    -------
    list[str]
        Sorted list of POSIX-style relative paths changed in ``base..head``.
    """
    out = run_git(repo_root, "diff", "--name-only", base, head)
    return sorted(line.strip().replace("\\", "/") for line in out.splitlines() if line.strip())


_RENAME_FIELDS = 3
_STATUS_FIELDS = 2


def list_changed_status(
    repo_root: Path,
    base: str,
    head: str = "HEAD",
) -> list[tuple[str, str, str | None]]:
    """List ``(status, path, old_path)`` entries between ``base`` and ``head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    base : str
        Base commit revision.
    head : str, default="HEAD"
        Target commit revision.

    Returns
    -------
    list[tuple[str, str, str | None]]
        Change entries where ``status`` is e.g. ``"A"``, ``"M"``, ``"D"``, or ``"R100"``,
        ``path`` is the destination path, and ``old_path`` is set for renames.
    """
    out = run_git(repo_root, "diff", "--name-status", base, head)
    entries: list[tuple[str, str, str | None]] = []
    for raw_line in out.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split("\t")
        status = parts[0]
        if status.startswith("R") and len(parts) >= _RENAME_FIELDS:
            old_path = parts[1].replace("\\", "/")
            new_path = parts[2].replace("\\", "/")
            entries.append((status, new_path, old_path))
        elif len(parts) >= _STATUS_FIELDS:
            path = parts[1].replace("\\", "/")
            entries.append((status, path, None))
    return entries


def show_file_at_rev(repo_root: Path, rev: str, rel_path: str) -> str:
    """Read a tracked file directly from a Git object without touching the worktree.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    rev : str
        Commit revision or SHA.
    rel_path : str
        POSIX-style relative path inside the repository.

    Returns
    -------
    str
        UTF-8 decoded file contents at ``rev``.
    """
    posix_path = rel_path.replace("\\", "/")
    return run_git(repo_root, "cat-file", "-p", f"{rev}:{posix_path}")


def list_tracked_files(repo_root: Path) -> list[str]:
    """List all Git-tracked files in ``repo_root``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.

    Returns
    -------
    list[str]
        Sorted list of POSIX-style relative paths tracked by Git.
    """
    out = run_git(repo_root, "ls-files")
    return sorted(line.strip().replace("\\", "/") for line in out.splitlines() if line.strip())


def list_commit_identities(repo_root: Path, base: str, head: str = "HEAD") -> set[str]:
    """Return lowercased author and committer names/emails across ``base..head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    base : str
        Base commit revision.
    head : str, default="HEAD"
        Target commit revision.

    Returns
    -------
    set[str]
        Set of lowercased author/committer names and email addresses in ``base..head``.
    """
    out = run_git(repo_root, "log", "--format=%ae%n%an%n%ce%n%cn", f"{base}..{head}")
    return {line.strip().lower() for line in out.splitlines() if line.strip()}
