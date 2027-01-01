# Design: Wave 3 — Extensible Acceptance Profiles and Pluggable Example Handlers

## 1. Consumer-Defined Acceptance Profiles (`src/custos/_contracts/profiles.py`)

- Config: `[tool.custos].profiles_dir = ".custos/profiles"` (string, default `".custos/profiles"`).
- Lookup order for `load_profile(repo_root, profile_name, profiles_dir=...)`:
  1. Project-local `<profiles_dir>/<name>.yaml` or `<profiles_dir>/<name>.yml` (if present).
  2. Built-in bundled template via `custos.schemas.load_acceptance_template(name)`.
  3. Unknown profile raises `ProfileError(..., code="plan.invalid_profile")`.
- Monotonic inheritance (`extends`):
  - Track active resolution stack; revisiting a profile raises `ProfileError(..., code="profile.cycle_detected")`.
  - If a child explicitly sets `default_tier` strictly lower than parent's `default_tier` (`tier_rank(child) < tier_rank(parent)`), raise `ProfileError(..., code="profile.downgrade_forbidden")`.
  - If a child declares `remove_checks`, `drop_checks`, `remove_obligations`, or `drop_obligations` (non-empty), raise `ProfileError(..., code="profile.downgrade_forbidden")`.
  - Effective `checks` = deduplicated union preserving order (`parent.checks + child.checks`).
  - Effective `obligations` = merged list by `id` (preserving parent obligations; adding new child obligations; rejecting weakening/removal).
  - Effective `default_tier` = `max_tier(parent.default_tier, child.default_tier)`.
- CLI `plan --profile`: accept any string (no longer restricted to the 5 built-in names in `argparse`).

## 2. Pluggable Documentation Example Handlers (`src/custos/config.py`, `src/custos/hygiene.py`)

- Config dataclass `ExampleHandlerConfig(language, command, modes, default_mode)` under `HygieneConfig.example_handlers: tuple[ExampleHandlerConfig, ...] = ()`.
- TOML schema:
  ```toml
  [[tool.custos.hygiene.example_handlers]]
  language = "yaml"
  command = ["{python}", "-m", "tools.verify_example", "--mode", "{mode}", "{example}"]
  modes = ["validate", "compile", "execute", "expect_error"]
  default_mode = "validate"
  ```
- Markdown fence parsing:
  - Match fenced blocks ` ```<lang>[ <info-string>]\n<body>\n``` ` (preserving existing `python` default behavior when no custom handler overrides `language = "python"`).
  - Extract optional `custos:mode=<mode>` from `<info-string>`; default to `handler.default_mode`.
  - If `mode == "fragment"` and `"fragment"` not in `handler.modes`, skip silently.
  - If `mode` is not in `handler.modes`, emit `hygiene.docs_example_invalid_mode` (exit `1`).
  - Write block body to a temp file (with appropriate extension, e.g. `.yaml` / `.py` / `.txt`), substitute `{python}`, `{mode}`, `{example}`, `{source_file}`, `{block_index}`, and run subprocess in `repo_root`. Non-zero exit emits `hygiene.docs_example_failed` with `path`, `language`, `mode`, `block_index`.
