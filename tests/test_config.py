"""Independent tests for configuration loading and path-floor risk tier resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from custos.config import (
    RISK_TIERS,
    ConfigError,
    CustosConfig,
    RiskDowngradeError,
    load_config,
    max_tier,
    resolve_effective_tier,
    resolve_path_floor,
    tier_rank,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_load_config_defaults_when_pyproject_missing(tmp_path: Path) -> None:
    cfg = load_config(tmp_path)
    assert isinstance(cfg, CustosConfig)
    assert cfg.runner == "pytest"
    assert cfg.openspec is True
    assert cfg.default_tier == "R2"
    assert cfg.risk_floor == ()
    assert cfg.hygiene.docstrings == "numpy"


def test_load_config_parses_full_tool_custos_table(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        """
[tool.custos]
runner = "unittest"
openspec = false
default_tier = "R1"
skills_target = ".custom/skills"

[tool.custos.risk_floor]
"README.md" = "R0"
"docs/**" = "R0"
"src/core/**" = "R2"
"src/core/gate.py" = "R4"

[tool.custos.hygiene]
docstrings = "off"
source_paths = ["src/core"]
forbid_regex = ["SECRET_[0-9]+"]
wheel_import_check = true
docs_examples = ["README.md", "docs/guide.md"]
import_boundaries = true
""".strip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.runner == "unittest"
    assert cfg.openspec is False
    assert cfg.default_tier == "R1"
    assert cfg.skills_target == ".custom/skills"
    assert dict(cfg.risk_floor)["src/core/gate.py"] == "R4"
    assert cfg.hygiene.docstrings == "off"
    assert cfg.hygiene.source_paths == ("src/core",)
    assert cfg.hygiene.forbid_regex == ("SECRET_[0-9]+",)
    assert cfg.hygiene.wheel_import_check is True
    assert cfg.hygiene.docs_examples == ("README.md", "docs/guide.md")
    assert cfg.hygiene.import_boundaries is True


def test_load_config_parses_runner_python_and_wheel_packages(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        """
[tool.custos]
runner = "pytest"
runner_python = ".venv/bin/python"
stand_commands = [["{python}", "-m", "pytest", "-m", "stand"]]

[tool.custos.hygiene]
wheel_import_check = true
wheel_packages = ["packages/alpha", "packages/beta"]
""".strip(),
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    assert cfg.runner_python == ".venv/bin/python"
    assert cfg.stand_commands == (("{python}", "-m", "pytest", "-m", "stand"),)
    assert cfg.hygiene.wheel_packages == ("packages/alpha", "packages/beta")


def test_load_config_rejects_invalid_stand_commands(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.custos]\nstand_commands = ["not-a-list-of-argv"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(tmp_path)


@pytest.mark.parametrize(
    "toml_body",
    [
        '[tool.custos]\nrunner = "nose2"\n',
        '[tool.custos]\ndefault_tier = "R9"\n',
        '[tool.custos.risk_floor]\n"src/**" = "HIGH"\n',
        '[tool.custos.hygiene]\ndocstrings = "google"\n',
        '[tool.custos.hygiene]\nforbid_regex = ["[unclosed"]\n',
        "not valid toml = [",
    ],
)
def test_load_config_rejects_invalid_values(tmp_path: Path, toml_body: str) -> None:
    (tmp_path / "pyproject.toml").write_text(toml_body, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(tmp_path)


def test_resolve_path_floor_uses_highest_matching_tier_and_default() -> None:
    cfg = CustosConfig(
        default_tier="R2",
        risk_floor=(
            ("README.md", "R0"),
            ("docs/**", "R0"),
            ("skills/**", "R1"),
            ("src/custos/**", "R2"),
            ("src/custos/gate.py", "R4"),
        ),
    )

    floor_empty, per_empty = resolve_path_floor([], cfg)
    assert floor_empty == "R0"
    assert per_empty == {}

    floor_docs, per_docs = resolve_path_floor(["README.md", "docs/a/b.md"], cfg)
    assert floor_docs == "R0"
    assert per_docs == {"README.md": "R0", "docs/a/b.md": "R0"}

    floor_gate, per_gate = resolve_path_floor(["skills/a/SKILL.md", "src\\custos\\gate.py"], cfg)
    assert floor_gate == "R4"
    assert per_gate["src/custos/gate.py"] == "R4"
    assert per_gate["skills/a/SKILL.md"] == "R1"

    floor_unmatched, per_unmatched = resolve_path_floor(["scripts/unknown.py"], cfg)
    assert floor_unmatched == "R2"
    assert per_unmatched["scripts/unknown.py"] == "R2"


def test_resolve_effective_tier_allows_escalation_and_rejects_downgrade() -> None:
    cfg = CustosConfig(
        default_tier="R2",
        risk_floor=(
            ("skills/**", "R1"),
            ("src/storage/**", "R3"),
        ),
    )

    effective, floor, _ = resolve_effective_tier(["skills/a/SKILL.md"], cfg, declared="R2")
    assert floor == "R1"
    assert effective == "R2"

    with pytest.raises(RiskDowngradeError) as exc_info:
        resolve_effective_tier(["src/storage/db.py"], cfg, declared="R2")
    assert exc_info.value.code == "risk.downgrade_forbidden"
    assert exc_info.value.floor == "R3"
    assert exc_info.value.declared == "R2"


def test_tier_rank_and_max_tier() -> None:
    assert [tier_rank(t) for t in RISK_TIERS] == [0, 1, 2, 3, 4]
    assert max_tier("R0", "R3", "R1") == "R3"
    with pytest.raises(ConfigError):
        tier_rank("R5")
