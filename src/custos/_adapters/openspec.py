"""OpenSpec directory discovery and specification delta parsing adapter."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

_REQUIREMENT_HEADING_RE = re.compile(r"^###\s+Requirement:\s*(.+?)\s*$")
_SCENARIO_HEADING_RE = re.compile(r"^####\s+Scenario:\s*(.+?)\s*$")
_DELTA_SECTION_RE = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED|RENAMED)\s+Requirements\s*$")


def extract_requirements_and_scenarios(spec_text: str) -> dict[str, list[str]]:
    """Extract ``### Requirement:`` headings mapped to their ``#### Scenario:`` titles.

    Parameters
    ----------
    spec_text : str
        Markdown text of an OpenSpec specification or delta specification.

    Returns
    -------
    dict[str, list[str]]
        Mapping of requirement names to ordered lists of scenario titles.
    """
    mapping: dict[str, list[str]] = {}
    current_req: str | None = None
    for line in spec_text.splitlines():
        stripped = line.strip()
        req_match = _REQUIREMENT_HEADING_RE.match(stripped)
        if req_match is not None:
            current_req = req_match.group(1)
            mapping.setdefault(current_req, [])
            continue
        if stripped.startswith("## "):
            current_req = None
            continue
        if current_req is not None:
            scen_match = _SCENARIO_HEADING_RE.match(stripped)
            if scen_match is not None:
                mapping[current_req].append(scen_match.group(1))
    return mapping


def find_nearest_openspec_dir(start: Path) -> Path | None:
    """Walk upward from ``start`` looking for an ``openspec`` directory.

    Parameters
    ----------
    start : Path
        Starting directory path.

    Returns
    -------
    Path or None
        Resolved ``openspec`` directory path if found, else ``None``.
    """
    current = start.resolve()
    for candidate in (current, *current.parents):
        probe = candidate / "openspec"
        if probe.is_dir():
            return probe.resolve()
    return None


def extract_delta_scenarios(spec_text: str) -> list[str]:
    """Extract ``#### Scenario:`` names under ADDED or MODIFIED Requirements sections.

    Parameters
    ----------
    spec_text : str
        Markdown text of an OpenSpec delta specification.

    Returns
    -------
    list[str]
        Ordered scenario titles declared under ADDED or MODIFIED sections.
    """
    active_section: str | None = None
    scenarios: list[str] = []
    for line in spec_text.splitlines():
        sec_match = _DELTA_SECTION_RE.match(line.strip())
        if sec_match is not None:
            active_section = sec_match.group(1)
            continue
        if line.startswith("## "):
            active_section = None
            continue
        if active_section in ("ADDED", "MODIFIED"):
            scen_match = _SCENARIO_HEADING_RE.match(line.strip())
            if scen_match is not None:
                scenarios.append(scen_match.group(1))
    return scenarios


def extract_all_scenarios(spec_text: str) -> set[str]:
    """Extract all ``#### Scenario:`` names from a main OpenSpec specification.

    Parameters
    ----------
    spec_text : str
        Markdown text of a main OpenSpec specification.

    Returns
    -------
    set[str]
        Set of scenario titles found in ``spec_text``.
    """
    return {
        m.group(1)
        for line in spec_text.splitlines()
        if (m := _SCENARIO_HEADING_RE.match(line.strip())) is not None
    }


def has_placeholder_purpose(spec_text: str) -> bool:
    """Return True if a main OpenSpec specification has an empty or ``TBD`` Purpose section.

    Parameters
    ----------
    spec_text : str
        Markdown text of a main OpenSpec specification.

    Returns
    -------
    bool
        ``True`` if ``## Purpose`` is present and empty or starts with ``TBD``.
    """
    in_purpose = False
    purpose_lines: list[str] = []
    for line in spec_text.splitlines():
        stripped = line.strip()
        if stripped == "## Purpose":
            in_purpose = True
            continue
        if in_purpose and stripped.startswith("## "):
            break
        if in_purpose and stripped:
            purpose_lines.append(stripped)
    if not in_purpose:
        return False
    if not purpose_lines:
        return True
    first = purpose_lines[0].upper()
    return first == "TBD" or first.startswith(("TBD ", "TBD-", "TBD:", "TBD."))


def check_archived_delta_scenarios(repo_root: Path, arch_path: Path) -> list[dict[str, Any]]:
    """Verify every ADDED/MODIFIED delta scenario exists in ``openspec/specs/``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    arch_path : Path
        Path to the archived OpenSpec change directory.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with codes ``archive.scenario_lost`` or
        ``archive.purpose_placeholder``.
    """
    specs_dir = arch_path / "specs"
    if not specs_dir.is_dir():
        return []
    violations: list[dict[str, Any]] = []
    for delta_file in sorted(specs_dir.rglob("spec.md")):
        rel_spec = delta_file.relative_to(specs_dir)
        expected = extract_delta_scenarios(delta_file.read_text(encoding="utf-8"))
        if not expected:
            continue
        main_spec = repo_root / "openspec" / "specs" / rel_spec
        if not main_spec.is_file():
            violations.append(
                {
                    "code": "archive.scenario_lost",
                    "capability": rel_spec.parent.as_posix(),
                    "message": (
                        f"Main spec missing for archived delta {rel_spec.as_posix()}: "
                        f"lost scenarios {expected}."
                    ),
                }
            )
            continue
        main_text = main_spec.read_text(encoding="utf-8")
        if has_placeholder_purpose(main_text):
            violations.append(
                {
                    "code": "archive.purpose_placeholder",
                    "capability": rel_spec.parent.as_posix(),
                    "message": (
                        f"Main spec openspec/specs/{rel_spec.as_posix()} still contains an "
                        "empty or TBD Purpose placeholder; fill it before strict validation."
                    ),
                }
            )
        present = extract_all_scenarios(main_text)
        violations.extend(
            {
                "code": "archive.scenario_lost",
                "capability": rel_spec.parent.as_posix(),
                "scenario": scenario,
                "message": (
                    f"Archived delta scenario '{scenario}' is missing from "
                    f"openspec/specs/{rel_spec.as_posix()}."
                ),
            }
            for scenario in expected
            if scenario not in present
        )
    return violations
