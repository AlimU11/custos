# Working on custos

## Independence and documentation

- Keep this repository completely self-contained and public-ready. Never reference private projects, corporate infrastructure, or internal repositories.
- Write all OpenSpec artifacts, documentation, and Python docstrings in English.
- Use NumPy style for every public Python docstring (`Parameters`, `Returns`, `Raises`, `Attributes` as applicable).

## Workflow

- Follow `openspec/` for all non-trivial changes. Freeze independent expectations before writing implementation code for `R2+` changes.
- Keep core runtime dependencies minimal (`pyyaml` and Python 3.12+ standard library). External tools (`pytest`, `tach`, `openspec`) are opt-in subprocess adapters only.
- Emit compact, deterministic JSON on stdout by default (`0` = pass, `1` = policy/verification failure, `2` = tool/input/environment error).
- Dogfood `custos` on itself once `v0.1` is implemented, including `R4` self-tests on temporary Git repositories.
