"""Unified obligation and 7-state evidence data model."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ObligationState(StrEnum):
    """Seven-state verification outcome for a concrete acceptance obligation.

    Attributes
    ----------
    PASSED : str
        Check executed and passed for this exact obligation.
    FAILED : str
        Check executed and failed.
    SKIPPED : str
        Check was collected but skipped at runtime (does NOT satisfy).
    NOT_COLLECTED : str
        Expected check or parameterized instance was never collected.
    ENV_ERROR : str
        Environment or tool failure prevented obtaining evidence.
    UNSUPPORTED : str
        Explicitly declared unsupported in ``PLAN`` with a reason.
    NOT_APPLICABLE : str
        Explicitly declared out-of-scope in ``PLAN`` with a reason.
    """

    PASSED = "PASSED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    NOT_COLLECTED = "NOT_COLLECTED"
    ENV_ERROR = "ENV_ERROR"
    UNSUPPORTED = "UNSUPPORTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


SATISFIED_STATES: frozenset[ObligationState] = frozenset(
    {
        ObligationState.PASSED,
        ObligationState.UNSUPPORTED,
        ObligationState.NOT_APPLICABLE,
    }
)


@dataclass(frozen=True)
class ExecutableCheck:
    """Single executable check bound to an obligation.

    Attributes
    ----------
    kind : str
        Check adapter kind (currently ``"pytest"``).
    nodeid : str
        Concrete or template-expanded check identifier (e.g. pytest nodeid).
    """

    kind: str
    nodeid: str


@dataclass(frozen=True)
class Obligation:
    """Concrete verification obligation derived from a requirement scenario and coordinates.

    Attributes
    ----------
    requirement : str
        Requirement identifier declared in ``acceptance.yaml``.
    scenario : str
        Scenario identifier declared under ``requirement``.
    scenario_title : str
        Human-readable scenario title matching OpenSpec ``#### Scenario:``.
    coords : dict[str, str]
        Concrete applicability coordinates (empty dict if non-dimensional).
    checks : tuple[ExecutableCheck, ...]
        Executable checks expected to satisfy this obligation when active.
    excluded_state : ObligationState or None
        Explicit ``UNSUPPORTED`` or ``NOT_APPLICABLE`` exclusion declared in ``PLAN``.
    exclusion_reason : str
        Human-readable justification required when ``excluded_state`` is set.
    """

    requirement: str
    scenario: str
    scenario_title: str
    coords: dict[str, str] = field(default_factory=dict)
    checks: tuple[ExecutableCheck, ...] = ()
    excluded_state: ObligationState | None = None
    exclusion_reason: str = ""


@dataclass(frozen=True)
class ObligationEvidence:
    """Evaluated evidence record for a single ``Obligation``.

    Attributes
    ----------
    obligation : Obligation
        The evaluated obligation definition.
    state : ObligationState
        Resolved 7-state outcome.
    satisfied : bool
        ``True`` only if ``state`` is in ``SATISFIED_STATES``.
    reason : str
        Diagnostic explanation or exclusion justification.
    """

    obligation: Obligation
    state: ObligationState
    satisfied: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize the evaluated obligation evidence into a JSON-ready dictionary.

        Returns
        -------
        dict[str, Any]
            Compact dictionary representation for CLI JSON output.
        """
        return {
            "requirement": self.obligation.requirement,
            "scenario": self.obligation.scenario,
            "scenario_title": self.obligation.scenario_title,
            "coords": dict(self.obligation.coords),
            "checks": [c.nodeid for c in self.obligation.checks],
            "state": self.state.value,
            "satisfied": self.satisfied,
            "reason": self.reason,
        }
