"""Configuration loading and path-floor risk tier resolution for custos."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

RISK_TIERS: tuple[str, ...] = ("R0", "R1", "R2", "R3", "R4")
RiskTier = Literal["R0", "R1", "R2", "R3", "R4"]

_VALID_RUNNERS: frozenset[str] = frozenset({"pytest", "unittest"})
_VALID_DOCSTRING_MODES: frozenset[str] = frozenset({"numpy", "off"})

DEFAULT_EVIDENCE_PATHS: tuple[str, ...] = (
    "tests/**",
    "test/**",
    "**/test_*.py",
    "**/*_test.py",
    "openspec/**",
    "pyproject.toml",
    ".github/**",
)


class ConfigError(ValueError):
    """Error raised when ``[tool.custos]`` configuration is invalid.

    Attributes
    ----------
    code : str
        Machine-readable error code, defaulting to ``"config.invalid"``.
    """

    def __init__(self, message: str, *, code: str = "config.invalid") -> None:
        """Initialize a configuration error.

        Parameters
        ----------
        message : str
            Human-readable description of the configuration problem.
        code : str, default="config.invalid"
            Stable error code emitted by the CLI.
        """
        super().__init__(message)
        self.code = code


class RiskDowngradeError(ValueError):
    """Error raised when a declared risk tier is lower than the path floor.

    Attributes
    ----------
    code : str
        Machine-readable error code (``"risk.downgrade_forbidden"``).
    floor : str
        Minimum risk tier required by the changed file paths.
    declared : str
        Risk tier declared by the caller or change metadata.
    """

    def __init__(self, *, floor: str, declared: str) -> None:
        """Initialize a risk downgrade error.

        Parameters
        ----------
        floor : str
            Computed minimum path-floor risk tier.
        declared : str
            Declared risk tier that attempted to downgrade below ``floor``.
        """
        super().__init__(f"Declared risk tier {declared} is below required path floor {floor}.")
        self.code = "risk.downgrade_forbidden"
        self.floor = floor
        self.declared = declared


@dataclass(frozen=True)
class ExampleHandlerConfig:
    """Configuration for a pluggable Markdown documentation example handler.

    Attributes
    ----------
    language : str
        Markdown fenced code block language tag (e.g. ``"yaml"``).
    command : tuple[str, ...]
        Argv template supporting ``{python}``, ``{mode}``, ``{example}``,
        ``{source_file}``, and ``{block_index}``.
    modes : tuple[str, ...]
        Allowed execution modes (e.g. ``("validate", "compile", "execute", "expect_error")``).
    default_mode : str
        Fallback mode used when a fenced block omits ``custos:mode=<mode>``.
    """

    language: str
    command: tuple[str, ...]
    modes: tuple[str, ...] = ("validate",)
    default_mode: str = "validate"


@dataclass(frozen=True)
class HygieneConfig:
    """Configuration for ``custos hygiene`` checks.

    Attributes
    ----------
    docstrings : str
        Docstring enforcement mode (``"numpy"`` or ``"off"``).
    source_paths : tuple[str, ...]
        Relative source directories scanned for public Python symbols.
    forbid_regex : tuple[str, ...]
        Regular expressions disallowed in tracked repository files.
    wheel_import_check : bool
        Whether to verify isolated wheel installation and import.
    wheel_packages : tuple[str, ...]
        Optional relative package directories or workspace members for wheel checks.
    docs_examples : tuple[str, ...]
        Markdown documentation files whose fenced code blocks are verified.
    example_handlers : tuple[ExampleHandlerConfig, ...]
        Optional pluggable handlers for non-Python or custom Markdown code blocks.
    import_boundaries : bool
        Whether to invoke the optional ``tach`` import-boundary adapter.
    """

    docstrings: str = "numpy"
    source_paths: tuple[str, ...] = ("src",)
    forbid_regex: tuple[str, ...] = ()
    wheel_import_check: bool = False
    wheel_packages: tuple[str, ...] = ()
    docs_examples: tuple[str, ...] = ()
    example_handlers: tuple[ExampleHandlerConfig, ...] = ()
    import_boundaries: bool = False


@dataclass(frozen=True)
class CustosConfig:
    """Top-level ``[tool.custos]`` configuration model.

    Attributes
    ----------
    runner : str
        Test runner adapter name (``"pytest"`` or ``"unittest"``).
    runner_python : str or None
        Optional explicit Python interpreter path used by ``custos verify``.
    stand_commands : tuple[tuple[str, ...], ...]
        Ordered argv commands executed when running ``custos verify --stage stand``.
    openspec : bool
        Whether OpenSpec workflow integration is enabled.
    default_tier : str
        Fallback risk tier applied to files not matching any ``risk_floor`` glob.
    risk_floor : tuple[tuple[str, str], ...]
        Ordered ``(glob_pattern, risk_tier)`` floor rules.
    hygiene : HygieneConfig
        Settings controlling ``custos hygiene`` checks.
    skills_target : str
        Default directory path for ``custos skills sync`` and drift checks.
    evidence_paths : tuple[str, ...]
        Glob patterns identifying test, fixture, and gate files for evidence review.
    freeze_instances : bool
        Whether ``custos plan`` collects and freezes parameterized pytest instances by default.
    freeze_dependencies : bool
        Whether ``custos plan`` freezes fixtures and helpers referenced by frozen tests.
    profiles_dir : str
        Relative directory path containing consumer-defined acceptance profile YAML files.
    require_attestation : bool
        Whether ``custos accept`` requires HMAC-SHA256 receipt attestation by default.
    attestation_key_env : str
        Environment variable name holding the HMAC-SHA256 receipt attestation key.
    enforce_reviewer_independence : bool
        Whether ``verify`` and ``accept`` require ``review.json`` ``reviewer_id`` to differ
        from all commit authors and committers in ``BASE..HEAD``.
    """

    runner: str = "pytest"
    runner_python: str | None = None
    stand_commands: tuple[tuple[str, ...], ...] = ()
    openspec: bool = True
    default_tier: str = "R2"
    risk_floor: tuple[tuple[str, str], ...] = ()
    hygiene: HygieneConfig = field(default_factory=HygieneConfig)
    skills_target: str = ".agents/skills"
    evidence_paths: tuple[str, ...] = DEFAULT_EVIDENCE_PATHS
    freeze_instances: bool = False
    freeze_dependencies: bool = False
    profiles_dir: str = ".custos/profiles"
    require_attestation: bool = False
    attestation_key_env: str = "CUSTOS_ATTESTATION_KEY"
    enforce_reviewer_independence: bool = False


def tier_rank(tier: str) -> int:
    """Return the integer ordinal rank (``0``-``4``) for a risk tier.

    Parameters
    ----------
    tier : str
        Risk tier label (``"R0"`` through ``"R4"``).

    Returns
    -------
    int
        Zero-based ordinal rank of ``tier``.

    Raises
    ------
    ConfigError
        If ``tier`` is not one of ``R0``-``R4``.
    """
    if tier not in RISK_TIERS:
        raise ConfigError(f"Invalid risk tier {tier!r}; expected one of {', '.join(RISK_TIERS)}.")
    return RISK_TIERS.index(tier)


def max_tier(*tiers: str) -> str:
    """Return the highest risk tier among the supplied tier labels.

    Parameters
    ----------
    *tiers : str
        One or more risk tier labels (``"R0"`` through ``"R4"``).

    Returns
    -------
    str
        The risk tier with the highest ordinal rank.

    Raises
    ------
    ConfigError
        If no tiers are provided or any tier label is invalid.
    """
    if not tiers:
        raise ConfigError("At least one risk tier is required.")
    best = tiers[0]
    best_rank = tier_rank(best)
    for candidate in tiers[1:]:
        rank = tier_rank(candidate)
        if rank > best_rank:
            best = candidate
            best_rank = rank
    return best


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a POSIX-style glob pattern with ``**`` support into a regex."""
    normalized = pattern.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    parts: list[str] = ["^"]
    idx = 0
    length = len(normalized)
    while idx < length:
        ch = normalized[idx]
        if ch == "*":
            if idx + 1 < length and normalized[idx + 1] == "*":
                if idx + 2 < length and normalized[idx + 2] == "/":
                    parts.append("(?:.*/)?")
                    idx += 3
                    continue
                parts.append(".*")
                idx += 2
                continue
            parts.append("[^/]*")
            idx += 1
        elif ch == "?":
            parts.append("[^/]")
            idx += 1
        elif ch == "[":
            end = normalized.find("]", idx + 1)
            if end == -1:
                parts.append(re.escape(ch))
                idx += 1
            else:
                content = normalized[idx + 1 : end]
                if content.startswith("!"):
                    content = "^" + content[1:]
                parts.append(f"[{content}]")
                idx = end + 1
        else:
            parts.append(re.escape(ch))
            idx += 1
    parts.append("$")
    return re.compile("".join(parts))


def glob_match(path: str, pattern: str) -> bool:
    """Match a relative repository path against a POSIX glob pattern.

    Parameters
    ----------
    path : str
        Relative file path (forward or backward slashes accepted).
    pattern : str
        Glob pattern supporting ``*``, ``?``, ``[...]``, and ``**``.

    Returns
    -------
    bool
        ``True`` if the normalized path matches ``pattern``.
    """
    normalized_path = path.replace("\\", "/")
    while normalized_path.startswith("./"):
        normalized_path = normalized_path[2:]
    return _glob_to_regex(pattern).match(normalized_path) is not None


def _as_str_tuple(raw: Any, *, field_name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and coerce an optional list of strings from TOML."""
    if raw is None:
        return default
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError(f"[tool.custos] field '{field_name}' must be a list of strings.")
    return tuple(raw)


def _as_command_list(raw: Any, *, field_name: str) -> tuple[tuple[str, ...], ...]:
    """Validate and coerce an optional list of argv string lists from TOML."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ConfigError(f"[tool.custos] field '{field_name}' must be a list of argv lists.")
    commands: list[tuple[str, ...]] = []
    for entry in raw:
        if (
            not isinstance(entry, list)
            or not entry
            or not all(isinstance(part, str) and part for part in entry)
        ):
            raise ConfigError(
                f"[tool.custos] field '{field_name}' entries must be non-empty lists of strings."
            )
        commands.append(tuple(entry))
    return tuple(commands)


def _as_bool(raw: Any, *, field_name: str, default: bool) -> bool:
    """Validate and coerce an optional boolean from TOML."""
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ConfigError(f"[tool.custos] field '{field_name}' must be a boolean.")
    return raw


def load_config(repo_root: Path) -> CustosConfig:
    """Load and validate ``[tool.custos]`` configuration from ``pyproject.toml``.

    Parameters
    ----------
    repo_root : Path
        Repository root directory containing an optional ``pyproject.toml``.

    Returns
    -------
    CustosConfig
        Validated configuration instance, falling back to defaults when
        ``pyproject.toml`` or ``[tool.custos]`` is absent.

    Raises
    ------
    ConfigError
        If ``pyproject.toml`` cannot be parsed or contains invalid ``[tool.custos]`` values.
    """
    pyproject_path = repo_root / "pyproject.toml"
    if not pyproject_path.is_file():
        return CustosConfig()

    try:
        raw_doc = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Failed to parse {pyproject_path}: {exc}") from exc

    tool_section = raw_doc.get("tool", {})
    if not isinstance(tool_section, dict):
        return CustosConfig()
    custos_raw = tool_section.get("custos")
    if custos_raw is None:
        return CustosConfig()
    if not isinstance(custos_raw, dict):
        raise ConfigError("[tool.custos] must be a TOML table.")

    runner = custos_raw.get("runner", "pytest")
    if not isinstance(runner, str) or runner not in _VALID_RUNNERS:
        raise ConfigError(
            f"Invalid [tool.custos].runner {runner!r}; expected one of {sorted(_VALID_RUNNERS)}."
        )

    runner_python_raw = custos_raw.get("runner_python")
    if runner_python_raw is not None and (
        not isinstance(runner_python_raw, str) or not runner_python_raw.strip()
    ):
        raise ConfigError("[tool.custos].runner_python must be a non-empty string.")
    runner_python: str | None = runner_python_raw
    stand_commands = _as_command_list(
        custos_raw.get("stand_commands"),
        field_name="stand_commands",
    )

    openspec = _as_bool(custos_raw.get("openspec"), field_name="openspec", default=True)
    freeze_instances = _as_bool(
        custos_raw.get("freeze_instances"),
        field_name="freeze_instances",
        default=False,
    )
    freeze_dependencies = _as_bool(
        custos_raw.get("freeze_dependencies"),
        field_name="freeze_dependencies",
        default=False,
    )
    profiles_dir = custos_raw.get("profiles_dir", ".custos/profiles")
    if not isinstance(profiles_dir, str) or not profiles_dir.strip():
        raise ConfigError("[tool.custos].profiles_dir must be a non-empty string.")
    require_attestation = _as_bool(
        custos_raw.get("require_attestation"),
        field_name="require_attestation",
        default=False,
    )
    attestation_key_env = custos_raw.get("attestation_key_env", "CUSTOS_ATTESTATION_KEY")
    if not isinstance(attestation_key_env, str) or not attestation_key_env.strip():
        raise ConfigError("[tool.custos].attestation_key_env must be a non-empty string.")
    enforce_reviewer_independence = _as_bool(
        custos_raw.get("enforce_reviewer_independence"),
        field_name="enforce_reviewer_independence",
        default=False,
    )

    default_tier = custos_raw.get("default_tier", "R2")
    if not isinstance(default_tier, str):
        raise ConfigError("[tool.custos].default_tier must be a string.")
    tier_rank(default_tier)

    skills_target = custos_raw.get("skills_target", ".agents/skills")
    if not isinstance(skills_target, str) or not skills_target.strip():
        raise ConfigError("[tool.custos].skills_target must be a non-empty string.")

    evidence_paths = _as_str_tuple(
        custos_raw.get("evidence_paths"),
        field_name="evidence_paths",
        default=DEFAULT_EVIDENCE_PATHS,
    )

    raw_floor = custos_raw.get("risk_floor", {})
    if not isinstance(raw_floor, dict):
        raise ConfigError("[tool.custos.risk_floor] must be a table of glob -> tier mappings.")
    risk_floor_items: list[tuple[str, str]] = []
    for pattern, tier in raw_floor.items():
        if not isinstance(pattern, str) or not isinstance(tier, str):
            raise ConfigError("[tool.custos.risk_floor] keys and values must be strings.")
        tier_rank(tier)
        risk_floor_items.append((pattern, tier))

    raw_hygiene = custos_raw.get("hygiene", {})
    if not isinstance(raw_hygiene, dict):
        raise ConfigError("[tool.custos.hygiene] must be a TOML table.")

    docstrings = raw_hygiene.get("docstrings", "numpy")
    if not isinstance(docstrings, str) or docstrings not in _VALID_DOCSTRING_MODES:
        raise ConfigError(
            f"Invalid [tool.custos.hygiene].docstrings {docstrings!r}; "
            f"expected one of {sorted(_VALID_DOCSTRING_MODES)}."
        )

    source_paths = _as_str_tuple(
        raw_hygiene.get("source_paths"),
        field_name="hygiene.source_paths",
        default=("src",),
    )
    forbid_regex = _as_str_tuple(
        raw_hygiene.get("forbid_regex"),
        field_name="hygiene.forbid_regex",
        default=(),
    )
    for pattern in forbid_regex:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(
                f"Invalid regex in [tool.custos.hygiene].forbid_regex {pattern!r}: {exc}"
            ) from exc

    wheel_import_check = _as_bool(
        raw_hygiene.get("wheel_import_check"),
        field_name="hygiene.wheel_import_check",
        default=False,
    )
    wheel_packages = _as_str_tuple(
        raw_hygiene.get("wheel_packages"),
        field_name="hygiene.wheel_packages",
        default=(),
    )
    docs_examples = _as_str_tuple(
        raw_hygiene.get("docs_examples"),
        field_name="hygiene.docs_examples",
        default=(),
    )
    raw_handlers = raw_hygiene.get("example_handlers", [])
    if not isinstance(raw_handlers, list):
        raise ConfigError("[tool.custos.hygiene].example_handlers must be a list of tables.")
    example_handlers_list: list[ExampleHandlerConfig] = []
    for entry in raw_handlers:
        if not isinstance(entry, dict):
            raise ConfigError("[tool.custos.hygiene.example_handlers] entries must be tables.")
        lang = entry.get("language")
        cmd = entry.get("command")
        if not isinstance(lang, str) or not lang.strip():
            raise ConfigError("example_handlers.language must be a non-empty string.")
        if (
            not isinstance(cmd, list)
            or not cmd
            or not all(isinstance(part, str) and part for part in cmd)
        ):
            raise ConfigError("example_handlers.command must be a non-empty list of strings.")
        modes = _as_str_tuple(
            entry.get("modes"),
            field_name="hygiene.example_handlers.modes",
            default=("validate",),
        )
        default_mode = entry.get("default_mode", modes[0] if modes else "validate")
        if not isinstance(default_mode, str) or not default_mode.strip():
            raise ConfigError("example_handlers.default_mode must be a non-empty string.")
        example_handlers_list.append(
            ExampleHandlerConfig(
                language=lang.strip().lower(),
                command=tuple(cmd),
                modes=modes,
                default_mode=default_mode.strip(),
            )
        )
    import_boundaries = _as_bool(
        raw_hygiene.get("import_boundaries"),
        field_name="hygiene.import_boundaries",
        default=False,
    )

    hygiene = HygieneConfig(
        docstrings=docstrings,
        source_paths=source_paths,
        forbid_regex=forbid_regex,
        wheel_import_check=wheel_import_check,
        wheel_packages=wheel_packages,
        docs_examples=docs_examples,
        example_handlers=tuple(example_handlers_list),
        import_boundaries=import_boundaries,
    )

    return CustosConfig(
        runner=runner,
        runner_python=runner_python,
        stand_commands=stand_commands,
        openspec=openspec,
        default_tier=default_tier,
        risk_floor=tuple(risk_floor_items),
        hygiene=hygiene,
        skills_target=skills_target,
        evidence_paths=evidence_paths,
        freeze_instances=freeze_instances,
        freeze_dependencies=freeze_dependencies,
        profiles_dir=profiles_dir,
        require_attestation=require_attestation,
        attestation_key_env=attestation_key_env.strip(),
        enforce_reviewer_independence=enforce_reviewer_independence,
    )


def resolve_path_floor(paths: Sequence[str], config: CustosConfig) -> tuple[str, dict[str, str]]:
    """Compute the minimum path-floor risk tier for a sequence of changed paths.

    Parameters
    ----------
    paths : Sequence[str]
        Relative file paths changed in the target Git range.
    config : CustosConfig
        Loaded ``custos`` configuration containing ``risk_floor`` and ``default_tier``.

    Returns
    -------
    tuple[str, dict[str, str]]
        A pair ``(floor_tier, per_file_tiers)`` where ``floor_tier`` is the maximum
        required tier across all paths (``"R0"`` when ``paths`` is empty) and
        ``per_file_tiers`` maps each normalized path to its resolved tier.
    """
    if not paths:
        return "R0", {}

    per_file: dict[str, str] = {}
    for raw_path in paths:
        norm = raw_path.replace("\\", "/")
        while norm.startswith("./"):
            norm = norm[2:]
        matched_tiers = [tier for pattern, tier in config.risk_floor if glob_match(norm, pattern)]
        per_file[norm] = max_tier(*matched_tiers) if matched_tiers else config.default_tier

    floor = max_tier(*per_file.values())
    return floor, per_file


def resolve_effective_tier(
    paths: Sequence[str],
    config: CustosConfig,
    declared: str | None = None,
) -> tuple[str, str, dict[str, str]]:
    """Resolve the effective risk tier, allowing escalation and rejecting downgrades.

    Parameters
    ----------
    paths : Sequence[str]
        Relative file paths changed in the target Git range.
    config : CustosConfig
        Loaded ``custos`` configuration.
    declared : str or None, default=None
        Optional explicitly declared risk tier.

    Returns
    -------
    tuple[str, str, dict[str, str]]
        A tuple ``(effective_tier, floor_tier, per_file_tiers)``.

    Raises
    ------
    ConfigError
        If ``declared`` is not a valid risk tier.
    RiskDowngradeError
        If ``declared`` is strictly lower than the computed ``floor_tier``.
    """
    floor, per_file = resolve_path_floor(paths, config)
    if declared is None:
        return floor, floor, per_file

    if tier_rank(declared) < tier_rank(floor):
        raise RiskDowngradeError(floor=floor, declared=declared)
    return declared, floor, per_file
