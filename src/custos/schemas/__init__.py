"""Bundled OpenSpec schema and profiled acceptance templates for custos."""

from __future__ import annotations

from importlib import resources
from typing import Any

import yaml

PROFILES: tuple[str, ...] = ("pure", "io", "storage", "optimizer", "cli")


def load_default_openspec_schema() -> dict[str, Any]:
    """Load the bundled default OpenSpec spec-driven schema definition.

    Returns
    -------
    dict[str, Any]
        Parsed YAML dictionary describing the default OpenSpec workflow schema.
    """
    raw = resources.files(__package__).joinpath("openspec-default.yaml").read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw)
    if not isinstance(loaded, dict):
        raise ValueError("Bundled openspec-default.yaml must parse as a mapping.")
    return loaded


def load_acceptance_template(profile: str) -> dict[str, Any]:
    """Load a bundled ``acceptance.yaml`` template for a risk profile.

    Parameters
    ----------
    profile : str
        Profile name: one of ``"pure"``, ``"io"``, ``"storage"``, ``"optimizer"``, or ``"cli"``.

    Returns
    -------
    dict[str, Any]
        Parsed YAML dictionary for the requested acceptance profile.

    Raises
    ------
    ValueError
        If ``profile`` is not a supported profile name.
    """
    if profile not in PROFILES:
        raise ValueError(
            f"Unknown acceptance profile {profile!r}; expected one of {', '.join(PROFILES)}."
        )
    filename = f"acceptance_{profile}.yaml"
    raw = resources.files(__package__).joinpath(filename).read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw)
    if not isinstance(loaded, dict):
        raise ValueError(f"Bundled {filename} must parse as a mapping.")
    return loaded


__all__ = ["PROFILES", "load_acceptance_template", "load_default_openspec_schema"]
