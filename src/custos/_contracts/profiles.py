"""Consumer-defined acceptance profile loader with monotonic inheritance."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import yaml

from custos.config import max_tier, tier_rank
from custos.schemas import PROFILES, load_acceptance_template

if TYPE_CHECKING:
    from pathlib import Path

_FORBIDDEN_DROP_KEYS: tuple[str, ...] = (
    "drop_obligations",
    "remove_obligations",
    "drop_checks",
    "remove_checks",
)

VALID_OBLIGATION_EVIDENCE: frozenset[str] = frozenset(
    {"test", "stand", "mutate", "matrix", "examples", "review", "dual_run"}
)


def validate_profile_obligations(
    raw_obligations: Any,
    *,
    profile_name: str = "<plan>",
) -> list[dict[str, Any]]:
    """Validate declared profile obligations and their ``evidence`` kinds.

    Parameters
    ----------
    raw_obligations : Any
        Raw ``obligations`` field from a profile or ``acceptance.yaml``.
    profile_name : str, default="<plan>"
        Profile label used in diagnostic messages.

    Returns
    -------
    list[dict[str, Any]]
        Structured ``profile.invalid_evidence`` or ``profile.invalid_obligation``
        violation dictionaries; empty when all obligations are valid.
    """
    if raw_obligations is None:
        return []
    if not isinstance(raw_obligations, list):
        return [
            {
                "code": "profile.invalid_obligation",
                "profile": profile_name,
                "message": (
                    f"Profile '{profile_name}' field 'obligations' must be a list of mappings."
                ),
            }
        ]

    errors: list[dict[str, Any]] = []
    seen_evidence: dict[str, str] = {}
    allowed_sorted = sorted(VALID_OBLIGATION_EVIDENCE)
    for idx, entry in enumerate(raw_obligations):
        if not isinstance(entry, dict):
            errors.append(
                {
                    "code": "profile.invalid_obligation",
                    "profile": profile_name,
                    "message": (
                        f"Profile '{profile_name}' obligations[{idx}] must be a mapping "
                        f"with an 'id' key, got {type(entry).__name__}."
                    ),
                }
            )
            continue
        oid = entry.get("id")
        if not isinstance(oid, str) or not oid.strip():
            errors.append(
                {
                    "code": "profile.invalid_obligation",
                    "profile": profile_name,
                    "message": (
                        f"Profile '{profile_name}' obligations[{idx}] requires a "
                        "non-empty string 'id'."
                    ),
                }
            )
            continue
        clean_id = oid.strip()
        ev = entry.get("evidence")
        if not isinstance(ev, str) or not ev.strip() or ev not in VALID_OBLIGATION_EVIDENCE:
            errors.append(
                {
                    "code": "profile.invalid_evidence",
                    "profile": profile_name,
                    "obligation": clean_id,
                    "evidence": ev,
                    "allowed": allowed_sorted,
                    "message": (
                        f"Profile '{profile_name}' obligation '{clean_id}' declares "
                        f"unsupported evidence {ev!r}; allowed: {', '.join(allowed_sorted)}."
                    ),
                }
            )
            continue
        prev = seen_evidence.get(clean_id)
        if prev is not None and prev != ev:
            errors.append(
                {
                    "code": "profile.invalid_evidence",
                    "profile": profile_name,
                    "obligation": clean_id,
                    "evidence": ev,
                    "allowed": allowed_sorted,
                    "message": (
                        f"Profile '{profile_name}' declares duplicate obligation '{clean_id}' "
                        f"with conflicting evidence ({prev!r} vs {ev!r})."
                    ),
                }
            )
            continue
        seen_evidence[clean_id] = ev
    return errors


class ProfileError(ValueError):
    """Error raised when loading or resolving an acceptance profile fails.

    Attributes
    ----------
    code : str
        Machine-readable error code (``"plan.invalid_profile"``,
        ``"profile.cycle_detected"``, or ``"profile.downgrade_forbidden"``).
    is_policy_failure : bool
        ``True`` for policy violations (exit code ``1``), ``False`` for tool/input errors (``2``).
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "plan.invalid_profile",
        is_policy_failure: bool = False,
    ) -> None:
        """Initialize a profile resolution error.

        Parameters
        ----------
        message : str
            Human-readable diagnostic description.
        code : str, default="plan.invalid_profile"
            Stable CLI error code.
        is_policy_failure : bool, default=False
            Whether the failure represents a policy violation (exit ``1``).
        """
        super().__init__(message)
        self.code = code
        self.is_policy_failure = is_policy_failure


def _read_raw_profile(
    repo_root: Path,
    profile_name: str,
    profiles_dir: str,
) -> dict[str, Any]:
    """Read a raw profile YAML from ``profiles_dir`` or bundled built-in templates."""
    base_dir = repo_root / profiles_dir
    for suffix in (".yaml", ".yml"):
        candidate = base_dir / f"{profile_name}{suffix}"
        if candidate.is_file():
            try:
                loaded = yaml.safe_load(candidate.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError) as exc:
                raise ProfileError(
                    f"Failed to parse profile {candidate}: {exc}",
                    code="plan.invalid_profile",
                    is_policy_failure=False,
                ) from exc
            if not isinstance(loaded, dict):
                raise ProfileError(
                    f"Profile {candidate} must be a YAML mapping.",
                    code="plan.invalid_profile",
                    is_policy_failure=False,
                )
            return loaded

    if profile_name in PROFILES:
        return load_acceptance_template(profile_name)

    raise ProfileError(
        f"Unknown acceptance profile {profile_name!r}; not found in {profiles_dir!r} "
        f"or built-in profiles ({', '.join(PROFILES)}).",
        code="plan.invalid_profile",
        is_policy_failure=False,
    )


def _merge_checks(parent_checks: list[Any], child_checks: list[Any]) -> list[Any]:
    merged: list[Any] = []
    for item in [*parent_checks, *child_checks]:
        if item not in merged:
            merged.append(item)
    return merged


def _validate_raw_obligations(
    profile_name: str,
    raw_obligations: Any,
) -> list[dict[str, Any]]:
    if raw_obligations is None:
        return []
    errors = validate_profile_obligations(raw_obligations, profile_name=profile_name)
    if errors:
        first = errors[0]
        code = str(first["code"])
        raise ProfileError(
            str(first["message"]),
            code=code,
            is_policy_failure=(code == "profile.invalid_evidence"),
        )
    return [dict(entry) for entry in raw_obligations]


def _merge_obligations(
    parent_obs: list[dict[str, Any]],
    child_obs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for entry in parent_obs:
        oid = str(entry.get("id", ""))
        if not oid:
            continue
        by_id[oid] = dict(entry)
        order.append(oid)
    for entry in child_obs:
        oid = str(entry.get("id", ""))
        if not oid:
            continue
        if oid not in by_id:
            by_id[oid] = dict(entry)
            order.append(oid)
        else:
            merged = dict(by_id[oid])
            merged.update(entry)
            by_id[oid] = merged
    return [by_id[oid] for oid in order]


def _resolve_recursive(
    repo_root: Path,
    profile_name: str,
    profiles_dir: str,
    stack: list[str],
) -> dict[str, Any]:
    if profile_name in stack:
        cycle_path = " -> ".join([*stack, profile_name])
        raise ProfileError(
            f"Profile inheritance cycle detected: {cycle_path}.",
            code="profile.cycle_detected",
            is_policy_failure=True,
        )

    raw = _read_raw_profile(repo_root, profile_name, profiles_dir)

    for drop_key in _FORBIDDEN_DROP_KEYS:
        if raw.get(drop_key):
            raise ProfileError(
                f"Profile '{profile_name}' attempts to drop parent guarantees via '{drop_key}'.",
                code="profile.downgrade_forbidden",
                is_policy_failure=True,
            )

    from custos._contracts.schemas import validate_profile_doc  # noqa: PLC0415

    schema_errors = validate_profile_doc(raw, profile_name=profile_name)
    for err in schema_errors:
        if err.get("code") == "schema.unknown_key":
            raise ProfileError(
                str(err["message"]),
                code="schema.unknown_key",
                is_policy_failure=True,
            )

    child_obs = _validate_raw_obligations(profile_name, raw.get("obligations"))
    raw_min_tier = raw.get("minimum_tier")
    child_min_tier: str | None = str(raw_min_tier) if raw_min_tier is not None else None
    if child_min_tier is not None:
        tier_rank(child_min_tier)

    parent_name = raw.get("extends")
    if parent_name is None:
        result_doc: dict[str, Any] = {
            "schema_version": int(raw.get("schema_version", 1)),
            "profile": profile_name,
            "default_tier": str(raw.get("default_tier", "R2")),
            "checks": list(raw.get("checks", [])),
            "obligations": child_obs,
        }
        if child_min_tier is not None:
            result_doc["minimum_tier"] = child_min_tier
        return result_doc

    if not isinstance(parent_name, str) or not parent_name.strip():
        raise ProfileError(
            f"Profile '{profile_name}' has invalid 'extends' value: {parent_name!r}.",
            code="plan.invalid_profile",
            is_policy_failure=False,
        )

    parent = _resolve_recursive(
        repo_root,
        parent_name.strip(),
        profiles_dir,
        [*stack, profile_name],
    )

    parent_tier = str(parent.get("default_tier", "R2"))
    child_tier_raw = raw.get("default_tier")
    if child_tier_raw is not None:
        child_tier = str(child_tier_raw)
        if tier_rank(child_tier) < tier_rank(parent_tier):
            raise ProfileError(
                f"Profile '{profile_name}' declares default_tier {child_tier}, which is lower "
                f"than parent '{parent_name}' default_tier {parent_tier}.",
                code="profile.downgrade_forbidden",
                is_policy_failure=True,
            )
        effective_tier = max_tier(parent_tier, child_tier)
    else:
        effective_tier = parent_tier

    parent_min_tier: str | None = parent.get("minimum_tier")
    effective_min_tier: str | None = parent_min_tier
    if child_min_tier is not None:
        if parent_min_tier is not None and tier_rank(child_min_tier) < tier_rank(parent_min_tier):
            raise ProfileError(
                f"Profile '{profile_name}' declares minimum_tier {child_min_tier}, which is lower "
                f"than parent '{parent_name}' minimum_tier {parent_min_tier}.",
                code="profile.downgrade_forbidden",
                is_policy_failure=True,
            )
        effective_min_tier = (
            max_tier(parent_min_tier, child_min_tier)
            if parent_min_tier is not None
            else child_min_tier
        )

    merged_checks = _merge_checks(list(parent.get("checks", [])), list(raw.get("checks", [])))
    merged_obs = _merge_obligations(
        list(parent.get("obligations", [])),
        child_obs,
    )
    resolved_schema = max(int(parent.get("schema_version", 1)), int(raw.get("schema_version", 1)))

    resolved: dict[str, Any] = {
        "schema_version": resolved_schema,
        "profile": profile_name,
        "extends": parent_name.strip(),
        "default_tier": effective_tier,
        "checks": merged_checks,
        "obligations": merged_obs,
    }
    if effective_min_tier is not None:
        resolved["minimum_tier"] = effective_min_tier
    return resolved


def load_profile(
    repo_root: Path,
    profile_name: str,
    *,
    profiles_dir: str = ".custos/profiles",
) -> dict[str, Any]:
    """Load and monotonically resolve a built-in or project-local acceptance profile.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    profile_name : str
        Built-in profile name or project-local profile filename stem.
    profiles_dir : str, default=".custos/profiles"
        Relative directory path searched for project-local YAML profiles.

    Returns
    -------
    dict[str, Any]
        Resolved profile dictionary containing ``schema_version``, ``profile``,
        ``default_tier``, ``checks``, and ``obligations``.

    Raises
    ------
    ProfileError
        If the profile is unknown, malformed, cyclic (``profile.cycle_detected``),
        or attempts to weaken parent guarantees (``profile.downgrade_forbidden``).
    """
    return _resolve_recursive(repo_root, profile_name, profiles_dir, [])
