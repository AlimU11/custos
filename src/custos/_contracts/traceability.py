"""OpenSpec requirement-to-test traceability validation and impact analysis."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from custos._adapters.openspec import (
    extract_all_scenarios,
    extract_delta_scenarios,
)
from custos._contracts.applicability import expand_applicability_matrix

if TYPE_CHECKING:
    from pathlib import Path


def _collect_known_scenarios(repo_root: Path, change: str | None) -> tuple[set[str], set[str]]:
    """Return ``(all_known_scenarios, change_delta_scenarios)`` from OpenSpec."""
    known: set[str] = set()
    delta: set[str] = set()

    main_specs_dir = repo_root / "openspec" / "specs"
    if main_specs_dir.is_dir():
        for spec_file in sorted(main_specs_dir.rglob("spec.md")):
            known.update(extract_all_scenarios(spec_file.read_text(encoding="utf-8")))

    if change is not None:
        change_specs_dir = repo_root / "openspec" / "changes" / change / "specs"
        if change_specs_dir.is_dir():
            for delta_file in sorted(change_specs_dir.rglob("spec.md")):
                text = delta_file.read_text(encoding="utf-8")
                delta_titles = extract_delta_scenarios(text)
                delta.update(delta_titles)
                known.update(delta_titles)
                known.update(extract_all_scenarios(text))

    return known, delta


def validate_traceability(
    repo_root: Path,
    acceptance_doc: dict[str, Any],
    *,
    change: str | None = None,
) -> list[dict[str, Any]]:
    """Validate ``acceptance.yaml`` v2 ``requirements`` against OpenSpec specs and delta specs.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    acceptance_doc : dict[str, Any]
        Parsed ``acceptance.yaml`` mapping.
    change : str or None, default=None
        Active OpenSpec change name, if applicable.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with codes ``traceability.unknown_target`` or
        ``traceability.unmapped_scenario``.
    """
    raw_reqs = acceptance_doc.get("requirements")
    if not isinstance(raw_reqs, dict):
        return []

    errors: list[dict[str, Any]] = []
    known_scenarios, delta_scenarios = _collect_known_scenarios(repo_root, change)
    mapped_titles: set[str] = set()

    for req_id, req_entry in sorted(raw_reqs.items()):
        if not isinstance(req_entry, dict):
            continue
        spec_scenarios = known_scenarios
        raw_spec_path = req_entry.get("spec")
        if isinstance(raw_spec_path, str) and raw_spec_path.strip():
            candidate = repo_root / raw_spec_path
            if candidate.is_file():
                spec_scenarios = extract_all_scenarios(candidate.read_text(encoding="utf-8"))
            else:
                errors.append(
                    {
                        "code": "traceability.unknown_target",
                        "requirement": str(req_id),
                        "spec": raw_spec_path,
                        "message": f"Referenced OpenSpec file not found: {raw_spec_path}",
                    }
                )
                continue

        scenarios = req_entry.get("scenarios", {})
        if not isinstance(scenarios, dict):
            continue
        for scen_id, scen_entry in sorted(scenarios.items()):
            if not isinstance(scen_entry, dict):
                continue
            title = str(scen_entry.get("title", scen_id))
            mapped_titles.add(title)
            if spec_scenarios and title not in spec_scenarios:
                errors.append(
                    {
                        "code": "traceability.unknown_target",
                        "requirement": str(req_id),
                        "scenario": str(scen_id),
                        "title": title,
                        "message": (
                            f"Scenario '{title}' ({req_id}/{scen_id}) not found in OpenSpec."
                        ),
                    }
                )

    errors.extend(
        {
            "code": "traceability.unmapped_scenario",
            "scenario": delta_title,
            "message": (
                f"OpenSpec delta scenario '{delta_title}' is not mapped in "
                "acceptance.yaml requirements."
            ),
        }
        for delta_title in sorted(delta_scenarios)
        if delta_title not in mapped_titles
    )

    return errors


def validate_archived_traceability(
    repo_root: Path,
    acceptance_doc: dict[str, Any],
) -> list[dict[str, Any]]:
    """Verify traced scenarios in archived ``acceptance.yaml`` v2 exist in ``openspec/specs/``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    acceptance_doc : dict[str, Any]
        Parsed archived ``acceptance.yaml`` mapping.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error code ``archive.traceability_broken``.
    """
    raw_reqs = acceptance_doc.get("requirements")
    if not isinstance(raw_reqs, dict):
        return []

    main_scenarios, _ = _collect_known_scenarios(repo_root, change=None)
    errors: list[dict[str, Any]] = []

    for req_id, req_entry in sorted(raw_reqs.items()):
        if not isinstance(req_entry, dict):
            continue
        target_scenarios = main_scenarios
        raw_spec = req_entry.get("spec")
        if isinstance(raw_spec, str) and raw_spec.startswith("openspec/specs/"):
            spec_file = repo_root / raw_spec
            if not spec_file.is_file():
                errors.append(
                    {
                        "code": "archive.traceability_broken",
                        "requirement": str(req_id),
                        "spec": raw_spec,
                        "message": f"Traced main specification missing after archive: {raw_spec}",
                    }
                )
                continue
            target_scenarios = extract_all_scenarios(spec_file.read_text(encoding="utf-8"))

        scenarios = req_entry.get("scenarios", {})
        if not isinstance(scenarios, dict):
            continue
        for scen_id, scen_entry in sorted(scenarios.items()):
            if not isinstance(scen_entry, dict):
                continue
            title = str(scen_entry.get("title", scen_id))
            if title not in target_scenarios:
                errors.append(
                    {
                        "code": "archive.traceability_broken",
                        "requirement": str(req_id),
                        "scenario": str(scen_id),
                        "title": title,
                        "message": (
                            f"Traced scenario '{title}' ({req_id}/{scen_id}) is missing from "
                            "openspec/specs/ after archiving."
                        ),
                    }
                )

    return errors


def find_affected_guarantees(
    acceptance_doc: dict[str, Any],
    changed_paths: set[str],
    changed_tests: dict[str, set[str]],
) -> list[dict[str, Any]]:
    """Cross-reference modified or retired tests against ``acceptance.yaml`` v2 obligations.

    Parameters
    ----------
    acceptance_doc : dict[str, Any]
        Parsed ``acceptance.yaml`` mapping (``schema_version: 2``).
    changed_paths : set[str]
        Relative POSIX paths of deleted or modified evidence files.
    changed_tests : dict[str, set[str]]
        Mapping of relative POSIX file paths to modified or deleted test names.

    Returns
    -------
    list[dict[str, Any]]
        Sorted list of affected ``{requirement, scenario, scenario_title, coords, nodeid}`` dicts.
    """
    obligations, _ = expand_applicability_matrix(acceptance_doc)
    affected: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, tuple[tuple[str, str], ...]]] = set()

    for obl in obligations:
        for chk in obl.checks:
            norm = chk.nodeid.replace("\\", "/")
            parts = norm.split("::")
            rel_path = parts[0]
            base_test = ".".join(parts[1:]).split("[", 1)[0] if len(parts) > 1 else ""

            path_hit = rel_path in changed_paths and rel_path not in changed_tests
            test_hit = rel_path in changed_tests and (
                not changed_tests[rel_path] or base_test in changed_tests[rel_path]
            )
            if path_hit or test_hit:
                key = (obl.requirement, obl.scenario, norm, tuple(sorted(obl.coords.items())))
                if key in seen:
                    continue
                seen.add(key)
                affected.append(
                    {
                        "requirement": obl.requirement,
                        "scenario": obl.scenario,
                        "scenario_title": obl.scenario_title,
                        "coords": dict(obl.coords),
                        "nodeid": norm,
                    }
                )
    return affected
