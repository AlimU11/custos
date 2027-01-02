"""Applicability matrix expansion and 7-state evidence evaluation."""

from __future__ import annotations

import itertools
from typing import Any

from custos._contracts.obligations import (
    SATISFIED_STATES,
    ExecutableCheck,
    Obligation,
    ObligationEvidence,
    ObligationState,
)

_EXCLUSION_STATE_MAP: dict[str, ObligationState] = {
    "unsupported": ObligationState.UNSUPPORTED,
    "not_applicable": ObligationState.NOT_APPLICABLE,
}


def _normalize_nodeid(nodeid: str) -> str:
    return nodeid.replace("\\", "/")


_FUNC_NODEID_PARTS = 2
_METHOD_NODEID_PARTS = 3


def _nodeid_to_junit_key(nodeid: str) -> tuple[str, str]:
    """Convert pytest nodeid ``path::[Class::]fn[param]`` to ``(classname, raw_name)``."""
    parts = _normalize_nodeid(nodeid).split("::")
    rel_path = parts[0]
    mod_path = rel_path.removesuffix(".py").replace("/", ".")
    if len(parts) == _FUNC_NODEID_PARTS:
        return mod_path, parts[1]
    if len(parts) >= _METHOD_NODEID_PARTS:
        cls_chain = ".".join(parts[1:-1])
        return f"{mod_path}.{cls_chain}", parts[-1]
    return mod_path, ""


def _render_template(template: str, coords: dict[str, str]) -> str:
    rendered = template
    for key, value in coords.items():
        rendered = rendered.replace(f"{{{key}}}", value)
    return _normalize_nodeid(rendered)


def _expand_applies_to(
    dimensions: dict[str, list[str]],
    applies_to: dict[str, Any] | None,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    if not applies_to:
        return [{}], []

    errors: list[dict[str, Any]] = []
    axes: list[str] = []
    value_lists: list[list[str]] = []
    for axis, spec in sorted(applies_to.items()):
        if spec == "*":
            if axis not in dimensions or not dimensions[axis]:
                errors.append(
                    {
                        "code": "matrix.unknown_dimension",
                        "dimension": axis,
                        "message": f"Wildcard applies_to references unknown dimension '{axis}'.",
                    }
                )
                continue
            axes.append(axis)
            value_lists.append(list(dimensions[axis]))
        elif isinstance(spec, list) and all(isinstance(v, str) for v in spec):
            if not spec:
                errors.append(
                    {
                        "code": "matrix.empty_applies_to",
                        "dimension": axis,
                        "message": (
                            f"applies_to for dimension '{axis}' must not be an empty list; "
                            "declare explicit excluded cells with reasons instead."
                        ),
                    }
                )
                continue
            axes.append(axis)
            value_lists.append(list(spec))
        else:
            errors.append(
                {
                    "code": "matrix.invalid_applies_to",
                    "dimension": axis,
                    "message": f"Invalid applies_to specification for dimension '{axis}'.",
                }
            )
    if not axes:
        return [{}], errors

    coords_list = [dict(zip(axes, combo, strict=True)) for combo in itertools.product(*value_lists)]
    return coords_list, errors


def expand_applicability_matrix(
    acceptance_doc: dict[str, Any],
) -> tuple[list[Obligation], list[dict[str, Any]]]:
    """Expand ``dimensions`` and ``requirements`` from ``acceptance.yaml`` v2 into obligations.

    Parameters
    ----------
    acceptance_doc : dict[str, Any]
        Parsed ``acceptance.yaml`` mapping (``schema_version: 2``).

    Returns
    -------
    tuple[list[Obligation], list[dict[str, Any]]]
        ``(obligations, schema_errors)``.
    """
    errors: list[dict[str, Any]] = []
    raw_dims = acceptance_doc.get("dimensions", {})
    dimensions: dict[str, list[str]] = {}
    if isinstance(raw_dims, dict):
        for axis, vals in raw_dims.items():
            if isinstance(axis, str) and isinstance(vals, list):
                dimensions[axis] = [str(v) for v in vals]

    raw_reqs = acceptance_doc.get("requirements")
    if not isinstance(raw_reqs, dict):
        return [], []

    obligations: list[Obligation] = []
    for req_id, req_entry in sorted(raw_reqs.items()):
        if not isinstance(req_entry, dict):
            continue
        scenarios = req_entry.get("scenarios", {})
        if not isinstance(scenarios, dict):
            continue
        for scen_id, scen_entry in sorted(scenarios.items()):
            if not isinstance(scen_entry, dict):
                continue
            title = str(scen_entry.get("title", scen_id))
            raw_checks = scen_entry.get("checks", [])
            check_templates = (
                [
                    (str(chk.get("kind", "pytest")), chk["nodeid"])
                    for chk in raw_checks
                    if isinstance(chk, dict) and isinstance(chk.get("nodeid"), str)
                ]
                if isinstance(raw_checks, list)
                else []
            )

            active_coords, coord_errors = _expand_applies_to(
                dimensions, scen_entry.get("applies_to")
            )
            errors.extend(coord_errors)

            excluded_entries = scen_entry.get("excluded", [])
            excluded_by_key: dict[tuple[tuple[str, str], ...], tuple[ObligationState, str]] = {}
            if isinstance(excluded_entries, list):
                for exc in excluded_entries:
                    if not isinstance(exc, dict):
                        continue
                    raw_coords = exc.get("coords", {})
                    coords = (
                        {str(k): str(v) for k, v in raw_coords.items()}
                        if isinstance(raw_coords, dict)
                        else {}
                    )
                    raw_status = str(exc.get("status", "")).lower()
                    reason = str(exc.get("reason", "")).strip()
                    state = _EXCLUSION_STATE_MAP.get(raw_status)
                    if state is None or not reason:
                        errors.append(
                            {
                                "code": "matrix.invalid_exclusion",
                                "requirement": str(req_id),
                                "scenario": str(scen_id),
                                "message": (
                                    f"Exclusion for {req_id}/{scen_id} requires status "
                                    "'unsupported' or 'not_applicable' and a non-empty reason."
                                ),
                            }
                        )
                        continue
                    excluded_by_key[tuple(sorted(coords.items()))] = (state, reason)

            seen_keys: set[tuple[tuple[str, str], ...]] = set()
            for coords in active_coords:
                key = tuple(sorted(coords.items()))
                seen_keys.add(key)
                if key in excluded_by_key:
                    exc_state, exc_reason = excluded_by_key[key]
                    obligations.append(
                        Obligation(
                            requirement=str(req_id),
                            scenario=str(scen_id),
                            scenario_title=title,
                            coords=coords,
                            checks=(),
                            excluded_state=exc_state,
                            exclusion_reason=exc_reason,
                        )
                    )
                    continue
                rendered_checks = tuple(
                    ExecutableCheck(kind=kind, nodeid=_render_template(tpl, coords))
                    for kind, tpl in check_templates
                )
                obligations.append(
                    Obligation(
                        requirement=str(req_id),
                        scenario=str(scen_id),
                        scenario_title=title,
                        coords=coords,
                        checks=rendered_checks,
                    )
                )

            for key, (exc_state, exc_reason) in sorted(excluded_by_key.items()):
                if key in seen_keys:
                    continue
                obligations.append(
                    Obligation(
                        requirement=str(req_id),
                        scenario=str(scen_id),
                        scenario_title=title,
                        coords=dict(key),
                        checks=(),
                        excluded_state=exc_state,
                        exclusion_reason=exc_reason,
                    )
                )

    return obligations, errors


def evaluate_obligation_evidence(
    obligations: list[Obligation],
    detailed_outcomes: list[tuple[str, str, str, str]] | None,
) -> tuple[list[ObligationEvidence], list[dict[str, Any]]]:
    """Evaluate concrete obligations against observed JUnit test instance outcomes.

    Parameters
    ----------
    obligations : list[Obligation]
        Expanded obligation definitions from ``acceptance.yaml`` v2.
    detailed_outcomes : list[tuple[str, str, str, str]] or None
        Parsed JUnit ``(classname, base_name, raw_name, outcome)`` tuples, or
        ``None`` if pytest did not run in this stage.

    Returns
    -------
    tuple[list[ObligationEvidence], list[dict[str, Any]]]
        ``(evidence_list, violation_errors)``.
    """
    outcome_index: dict[tuple[str, str], list[str]] = {}
    if detailed_outcomes is not None:
        for classname, _base_name, raw_name, outcome in detailed_outcomes:
            outcome_index.setdefault((classname, raw_name), []).append(outcome)

    evidence_list: list[ObligationEvidence] = []
    errors: list[dict[str, Any]] = []

    for obl in obligations:
        if obl.excluded_state is not None:
            ev = ObligationEvidence(
                obligation=obl,
                state=obl.excluded_state,
                satisfied=obl.excluded_state in SATISFIED_STATES,
                reason=obl.exclusion_reason,
            )
            evidence_list.append(ev)
            continue

        if not obl.checks:
            ev = ObligationEvidence(
                obligation=obl,
                state=ObligationState.NOT_COLLECTED,
                satisfied=False,
                reason="No executable checks declared for active obligation.",
            )
            evidence_list.append(ev)
            errors.append(
                {
                    "code": "obligation.unsatisfied",
                    "requirement": obl.requirement,
                    "scenario": obl.scenario,
                    "coords": dict(obl.coords),
                    "state": ev.state.value,
                    "message": (
                        f"Obligation {obl.requirement}/{obl.scenario} {obl.coords} "
                        "has no executable checks."
                    ),
                }
            )
            continue

        if detailed_outcomes is None:
            ev = ObligationEvidence(
                obligation=obl,
                state=ObligationState.ENV_ERROR,
                satisfied=False,
                reason="No pytest JUnit outcomes available to verify obligation.",
            )
            evidence_list.append(ev)
            errors.append(
                {
                    "code": "obligation.unsatisfied",
                    "requirement": obl.requirement,
                    "scenario": obl.scenario,
                    "coords": dict(obl.coords),
                    "state": ev.state.value,
                    "message": (
                        f"Obligation {obl.requirement}/{obl.scenario} {obl.coords} "
                        "could not be verified (no pytest outcomes)."
                    ),
                }
            )
            continue

        resolved_state = ObligationState.PASSED
        reason = ""
        for chk in obl.checks:
            key = _nodeid_to_junit_key(chk.nodeid)
            matched = outcome_index.get(key, [])
            if not matched:
                resolved_state = ObligationState.NOT_COLLECTED
                reason = f"Expected check {chk.nodeid} was not collected."
                break
            if any(o in ("failed", "error") for o in matched):
                resolved_state = ObligationState.FAILED
                reason = f"Check {chk.nodeid} failed."
                break
            if any(o == "skipped" for o in matched):
                resolved_state = ObligationState.SKIPPED
                reason = f"Check {chk.nodeid} was skipped at runtime."
                break

        satisfied = resolved_state in SATISFIED_STATES
        ev = ObligationEvidence(
            obligation=obl,
            state=resolved_state,
            satisfied=satisfied,
            reason=reason,
        )
        evidence_list.append(ev)
        if not satisfied:
            errors.append(
                {
                    "code": "obligation.unsatisfied",
                    "requirement": obl.requirement,
                    "scenario": obl.scenario,
                    "coords": dict(obl.coords),
                    "state": resolved_state.value,
                    "message": (
                        f"Obligation {obl.requirement}/{obl.scenario} {obl.coords} "
                        f"resolved to {resolved_state.value}: {reason}"
                    ),
                }
            )

    return evidence_list, errors
