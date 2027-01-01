"""Shared CLI exit codes and structured command result model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

EXIT_OK: int = 0
EXIT_FAIL: int = 1
EXIT_ERROR: int = 2


@dataclass(frozen=True)
class CommandResult:
    """Structured outcome returned by every ``custos`` CLI subcommand.

    Attributes
    ----------
    command : str
        Name of the invoked subcommand.
    status : str
        Execution status: ``"pass"``, ``"fail"``, or ``"error"``.
    exit_code : int
        Process exit code (``0`` = pass, ``1`` = policy failure, ``2`` = tool/input error).
    data : dict[str, Any]
        Command-specific structured payload.
    errors : tuple[dict[str, Any], ...]
        Machine-readable error objects describing failures or environment issues.
    """

    command: str
    status: str
    exit_code: int
    data: dict[str, Any]
    errors: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the command result into a plain JSON-compatible dictionary.

        Returns
        -------
        dict[str, Any]
            Dictionary containing ``command``, ``status``, ``exit_code``, ``data``, and ``errors``.
        """
        return {
            "command": self.command,
            "status": self.status,
            "exit_code": self.exit_code,
            "data": self.data,
            "errors": list(self.errors),
        }
