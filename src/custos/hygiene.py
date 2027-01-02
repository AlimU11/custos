"""Package and documentation hygiene checks (docstrings, leaks, wheel, examples, tach)."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from custos._git import GitError, list_tracked_files, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.receipts import sanitized_subprocess_env, write_receipt_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from custos.config import CustosConfig, ExampleHandlerConfig

_PARAMS_SECTION_RE = re.compile(r"(?m)^\s*Parameters\s*\r?\n\s*-{3,}\s*$")
_ATTRS_SECTION_RE = re.compile(r"(?m)^\s*Attributes\s*\r?\n\s*-{3,}\s*$")
_PY_FENCE_RE = re.compile(r"```python\s*\r?\n(.*?)```", re.DOTALL)


def _is_dataclass(node: ast.ClassDef) -> bool:
    """Return True if a class definition carries a ``@dataclass`` decorator."""
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name) and target.id == "dataclass":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "dataclass":
            return True
    return False


def _non_self_params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Return parameter names excluding ``self`` and ``cls``."""
    names = [
        arg.arg
        for arg in (*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs)
        if arg.arg not in {"self", "cls"}
    ]
    if func.args.vararg is not None:
        names.append(func.args.vararg.arg)
    if func.args.kwarg is not None:
        names.append(func.args.kwarg.arg)
    return names


def _check_function_docstring(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    symbol: str,
    rel_path: str,
) -> list[dict[str, Any]]:
    """Validate NumPy docstring presence and ``Parameters`` section for one function."""
    violations: list[dict[str, Any]] = []
    doc = ast.get_docstring(node)
    if not doc or not doc.strip():
        violations.append(
            {
                "code": "hygiene.docstring_missing",
                "symbol": symbol,
                "path": rel_path,
                "message": f"Public symbol '{symbol}' in {rel_path} is missing a docstring.",
            }
        )
        return violations

    params = _non_self_params(node)
    if params and not _PARAMS_SECTION_RE.search(doc):
        violations.append(
            {
                "code": "hygiene.docstring_section_missing",
                "symbol": symbol,
                "path": rel_path,
                "message": (
                    f"Public symbol '{symbol}' in {rel_path} has parameters {params} "
                    "but is missing a NumPy 'Parameters' section."
                ),
            }
        )
    return violations


def check_numpy_docstrings(
    repo_root: Path,
    source_paths: Sequence[str],
) -> list[dict[str, Any]]:
    """Verify public modules, classes, dataclass fields, and functions have NumPy docstrings.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    source_paths : Sequence[str]
        Relative source directories to scan recursively for ``.py`` files.

    Returns
    -------
    list[dict[str, Any]]
        List of violation dictionaries; empty when all public symbols comply.
    """
    violations: list[dict[str, Any]] = []
    for sp in source_paths:
        base = repo_root / sp
        if not base.exists():
            continue
        py_files = [base] if base.is_file() else sorted(base.rglob("*.py"))
        for py_file in py_files:
            if py_file.stem.startswith("_") and py_file.name != "__init__.py":
                continue
            rel_path = py_file.relative_to(repo_root).as_posix()
            mod_name = py_file.stem if py_file.name != "__init__.py" else py_file.parent.name
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel_path)
            except SyntaxError as exc:
                violations.append(
                    {
                        "code": "hygiene.syntax_error",
                        "symbol": mod_name,
                        "path": rel_path,
                        "message": f"SyntaxError while parsing {rel_path}: {exc}",
                    }
                )
                continue

            mod_doc = ast.get_docstring(tree)
            if not mod_doc or not mod_doc.strip():
                violations.append(
                    {
                        "code": "hygiene.docstring_missing",
                        "symbol": mod_name,
                        "path": rel_path,
                        "message": (
                            f"Public module '{mod_name}' ({rel_path}) is missing a docstring."
                        ),
                    }
                )

            for stmt in tree.body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if stmt.name.startswith("_"):
                        continue
                    violations.extend(
                        _check_function_docstring(stmt, f"{mod_name}.{stmt.name}", rel_path)
                    )
                elif isinstance(stmt, ast.ClassDef):
                    if stmt.name.startswith("_"):
                        continue
                    cls_symbol = f"{mod_name}.{stmt.name}"
                    cls_doc = ast.get_docstring(stmt)
                    if not cls_doc or not cls_doc.strip():
                        violations.append(
                            {
                                "code": "hygiene.docstring_missing",
                                "symbol": cls_symbol,
                                "path": rel_path,
                                "message": (
                                    f"Public class '{cls_symbol}' in {rel_path} "
                                    "is missing a docstring."
                                ),
                            }
                        )
                    elif _is_dataclass(stmt):
                        public_fields = [
                            item.target.id
                            for item in stmt.body
                            if isinstance(item, ast.AnnAssign)
                            and isinstance(item.target, ast.Name)
                            and not item.target.id.startswith("_")
                        ]
                        if public_fields and not _ATTRS_SECTION_RE.search(cls_doc):
                            violations.append(
                                {
                                    "code": "hygiene.docstring_section_missing",
                                    "symbol": cls_symbol,
                                    "path": rel_path,
                                    "message": (
                                        f"Dataclass '{cls_symbol}' in {rel_path} has fields "
                                        f"{public_fields} but lacks a NumPy 'Attributes' section."
                                    ),
                                }
                            )

                    for item in stmt.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            if item.name.startswith("_"):
                                continue
                            violations.extend(
                                _check_function_docstring(
                                    item, f"{cls_symbol}.{item.name}", rel_path
                                )
                            )
    return violations


def check_forbidden_patterns(
    repo_root: Path,
    patterns: Sequence[str],
) -> list[dict[str, Any]]:
    """Scan tracked repository files against forbidden regular expressions.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    patterns : Sequence[str]
        Regular expression strings disallowed in tracked text files.

    Returns
    -------
    list[dict[str, Any]]
        List of leak violation dictionaries; empty when no file matches.
    """
    if not patterns:
        return []
    compiled = [(pat, re.compile(pat)) for pat in patterns]

    try:
        rel_files = list_tracked_files(repo_root)
    except GitError:
        rel_files = sorted(
            p.relative_to(repo_root).as_posix()
            for p in repo_root.rglob("*")
            if p.is_file() and ".git" not in p.parts
        )

    violations: list[dict[str, Any]] = []
    for rel_path in rel_files:
        file_path = repo_root / rel_path
        if not file_path.is_file():
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for pat_str, regex in compiled:
            if regex.search(content):
                violations.append(
                    {
                        "code": "hygiene.forbidden_pattern",
                        "path": rel_path,
                        "pattern": pat_str,
                        "message": f"Forbidden pattern {pat_str!r} matched in {rel_path}.",
                    }
                )
    return violations


def _detect_package_import_name(repo_root: Path) -> str:
    """Resolve the top-level importable package name from ``pyproject.toml``."""
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return repo_root.name.replace("-", "_")
    doc = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    uv_mod = doc.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name")
    if isinstance(uv_mod, str) and uv_mod:
        return uv_mod
    proj_name = doc.get("project", {}).get("name")
    if isinstance(proj_name, str) and proj_name:
        return proj_name.replace("-", "_")
    return repo_root.name.replace("-", "_")


def _venv_python(venv_dir: Path) -> Path:
    """Return the Python executable path inside a virtual environment."""
    win_py = venv_dir / "Scripts" / "python.exe"
    if win_py.exists():
        return win_py
    return venv_dir / "bin" / "python"


def _discover_wheel_targets(
    repo_root: Path,
    configured: Sequence[str] = (),
) -> tuple[list[tuple[Path, str]], bool]:
    """Return ``(targets, is_workspace)`` where each target is ``(pkg_dir, import_name)``."""
    if configured:
        targets: list[tuple[Path, str]] = []
        seen: set[Path] = set()
        for pattern in configured:
            for match in sorted(repo_root.glob(pattern)):
                if match.is_dir() and (match / "pyproject.toml").is_file():
                    resolved = match.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        targets.append((resolved, _detect_package_import_name(resolved)))
        if targets:
            return targets, len(targets) > 1

    root_pyproject = repo_root / "pyproject.toml"
    if root_pyproject.is_file():
        doc = tomllib.loads(root_pyproject.read_text(encoding="utf-8"))
        ws_members = doc.get("tool", {}).get("uv", {}).get("workspace", {}).get("members")
        if isinstance(ws_members, list) and ws_members:
            targets = []
            seen = set()
            if isinstance(doc.get("project"), dict):
                resolved_root = repo_root.resolve()
                seen.add(resolved_root)
                targets.append((resolved_root, _detect_package_import_name(resolved_root)))
            for pattern in ws_members:
                if not isinstance(pattern, str):
                    continue
                for match in sorted(repo_root.glob(pattern)):
                    if match.is_dir() and (match / "pyproject.toml").is_file():
                        resolved = match.resolve()
                        if resolved not in seen:
                            seen.add(resolved)
                            targets.append((resolved, _detect_package_import_name(resolved)))
            if targets:
                return targets, True

    resolved_root = repo_root.resolve()
    return [(resolved_root, _detect_package_import_name(resolved_root))], False


def _uv_build_wheels(
    uv_bin: str,
    cwd: Path,
    dist_dir: Path,
    *,
    all_packages: bool,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    """Run ``uv build --wheel`` with offline-first fallback."""
    base_cmd = [uv_bin, "build", "--wheel"]
    if all_packages:
        base_cmd.append("--all-packages")
    offline_cmd = [*base_cmd, "--offline", "--out-dir", str(dist_dir)]
    proc = subprocess.run(
        offline_cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode == 0:
        return proc
    online_cmd = [*base_cmd, "--out-dir", str(dist_dir)]
    return subprocess.run(
        online_cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def check_wheel_import(
    repo_root: Path,
    *,
    wheel_packages: Sequence[str] = (),
    attestation_key_env: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Build wheel(s) and verify top-level imports inside an isolated virtual environment.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory containing ``pyproject.toml``.
    wheel_packages : Sequence[str], default=()
        Optional package directory globs to build and verify together.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from child processes.

    Returns
    -------
    tuple[list[dict[str, Any]], bool]
        A pair ``(violations, is_tool_error)``.
    """
    uv_bin = shutil.which("uv")
    if uv_bin is None:
        return (
            [
                {
                    "code": "hygiene.uv_unavailable",
                    "message": "Isolated wheel check requires 'uv' on PATH.",
                }
            ],
            True,
        )

    sub_env = sanitized_subprocess_env(key_env=attestation_key_env)
    targets, is_workspace = _discover_wheel_targets(repo_root, wheel_packages)
    with tempfile.TemporaryDirectory(prefix="custos-wheel-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        dist_dir = tmp_path / "dist"
        venv_dir = tmp_path / "venv"

        if is_workspace and not wheel_packages:
            build = _uv_build_wheels(uv_bin, repo_root, dist_dir, all_packages=True, env=sub_env)
            if build.returncode != 0:
                return (
                    [
                        {
                            "code": "hygiene.wheel_build_failed",
                            "message": (
                                f"Wheel build failed: {(build.stderr or build.stdout).strip()}"
                            ),
                        }
                    ],
                    False,
                )
        else:
            for pkg_dir, _pkg_name in targets:
                build = _uv_build_wheels(uv_bin, pkg_dir, dist_dir, all_packages=False, env=sub_env)
                if build.returncode != 0:
                    return (
                        [
                            {
                                "code": "hygiene.wheel_build_failed",
                                "message": (
                                    f"Wheel build failed for {pkg_dir}: "
                                    f"{(build.stderr or build.stdout).strip()}"
                                ),
                            }
                        ],
                        False,
                    )

        wheels = sorted(dist_dir.glob("*.whl"))
        if not wheels:
            return (
                [
                    {
                        "code": "hygiene.wheel_build_failed",
                        "message": "No .whl artifact produced by uv build.",
                    }
                ],
                False,
            )

        venv_proc = subprocess.run(
            [uv_bin, "venv", str(venv_dir)],
            cwd=tmp_path,
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if venv_proc.returncode != 0:
            return (
                [
                    {
                        "code": "hygiene.wheel_env_failed",
                        "message": f"Failed to create isolated venv: {venv_proc.stderr.strip()}",
                    }
                ],
                True,
            )

        vpy = _venv_python(venv_dir)
        wheel_args = [str(w) for w in wheels]
        install = subprocess.run(
            [
                uv_bin,
                "pip",
                "install",
                "--offline",
                "--find-links",
                str(dist_dir),
                "--python",
                str(vpy),
                *wheel_args,
            ],
            cwd=tmp_path,
            env=sub_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if install.returncode != 0:
            install = subprocess.run(
                [
                    uv_bin,
                    "pip",
                    "install",
                    "--find-links",
                    str(dist_dir),
                    "--python",
                    str(vpy),
                    *wheel_args,
                ],
                cwd=tmp_path,
                env=sub_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        if install.returncode != 0:
            return (
                [
                    {
                        "code": "hygiene.wheel_install_failed",
                        "message": (
                            f"Wheel install failed: {(install.stderr or install.stdout).strip()}"
                        ),
                    }
                ],
                False,
            )

        violations: list[dict[str, Any]] = []
        for _pkg_dir, pkg_name in targets:
            imp = subprocess.run(
                [str(vpy), "-I", "-c", f"import {pkg_name}"],
                cwd=tmp_path,
                env=sub_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if imp.returncode != 0:
                violations.append(
                    {
                        "code": "hygiene.wheel_import_failed",
                        "package": pkg_name,
                        "message": (
                            f"Importing '{pkg_name}' from isolated wheel failed: "
                            f"{(imp.stderr or imp.stdout).strip()}"
                        ),
                    }
                )
        if violations:
            return violations, False

    return [], False


_FENCE_BLOCK_RE = re.compile(
    r"```([A-Za-z0-9_+-]+)([^\n]*)\n(.*?)```",
    re.DOTALL,
)
_CUSTOS_MODE_RE = re.compile(r"\bcustos:mode=([A-Za-z0-9_-]+)\b")


def _resolve_example_python(repo_root: Path, config: CustosConfig) -> str:
    """Resolve the Python executable substituted for ``{python}`` in example handlers."""
    if config.runner_python is not None:
        candidate = Path(config.runner_python)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        return os.path.abspath(candidate)  # noqa: PTH100
    for rel in (Path(".venv/Scripts/python.exe"), Path(".venv/bin/python")):
        venv_py = repo_root / rel
        if venv_py.is_file():
            return os.path.abspath(venv_py)  # noqa: PTH100
    return os.path.abspath(sys.executable)  # noqa: PTH100


def check_docs_examples(
    repo_root: Path,
    doc_files: Sequence[str],
    *,
    example_handlers: Sequence[ExampleHandlerConfig] = (),
    python_exe: str | None = None,
    attestation_key_env: str | None = None,
) -> list[dict[str, Any]]:
    """Verify fenced code blocks from configured Markdown documents.

    Executes built-in ``python`` blocks by default (unless overridden by a
    configured ``language = "python"`` handler) and dispatches other configured
    languages to pluggable subprocess handlers supporting ``custos:mode=<mode>``.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    doc_files : Sequence[str]
        Relative paths to Markdown files to scan for fenced code blocks.
    example_handlers : Sequence[ExampleHandlerConfig], default=()
        Optional pluggable handlers configured under
        ``[[tool.custos.hygiene.example_handlers]]``.
    python_exe : str or None, default=None
        Optional Python executable substituted for ``{python}`` in handler commands.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from example subprocesses.

    Returns
    -------
    list[dict[str, Any]]
        List of execution failure dictionaries; empty when all examples pass.
    """
    violations: list[dict[str, Any]] = []
    env = sanitized_subprocess_env(
        extra={"PYTHONDONTWRITEBYTECODE": "1"},
        key_env=attestation_key_env,
    )
    handlers_by_lang = {h.language.lower(): h for h in example_handlers}
    py_bin = python_exe or sys.executable

    for rel_doc in doc_files:
        doc_path = repo_root / rel_doc
        if not doc_path.is_file():
            violations.append(
                {
                    "code": "hygiene.docs_missing",
                    "path": rel_doc,
                    "message": f"Configured documentation file not found: {rel_doc}",
                }
            )
            continue

        content = doc_path.read_text(encoding="utf-8")
        per_lang_counts: dict[str, int] = {}
        for match in _FENCE_BLOCK_RE.finditer(content):
            lang = match.group(1).strip().lower()
            info = match.group(2) or ""
            body = match.group(3)

            handler = handlers_by_lang.get(lang)
            if handler is None:
                if lang != "python":
                    continue
                per_lang_counts[lang] = per_lang_counts.get(lang, 0) + 1
                idx = per_lang_counts[lang]
                proc = subprocess.run(
                    [py_bin, "-c", body],
                    cwd=repo_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                if proc.returncode != 0:
                    violations.append(
                        {
                            "code": "hygiene.docs_example_failed",
                            "path": rel_doc,
                            "language": "python",
                            "block_index": idx,
                            "message": (
                                f"Python example #{idx} in {rel_doc} failed: "
                                f"{(proc.stderr or proc.stdout).strip()}"
                            ),
                        }
                    )
                continue

            per_lang_counts[lang] = per_lang_counts.get(lang, 0) + 1
            idx = per_lang_counts[lang]
            mode_match = _CUSTOS_MODE_RE.search(info)
            mode = mode_match.group(1) if mode_match is not None else handler.default_mode
            if mode == "fragment" and "fragment" not in handler.modes:
                continue
            if mode not in handler.modes:
                violations.append(
                    {
                        "code": "hygiene.docs_example_invalid_mode",
                        "path": rel_doc,
                        "language": lang,
                        "mode": mode,
                        "block_index": idx,
                        "message": (
                            f"Unsupported mode {mode!r} for {lang} example #{idx} in {rel_doc}; "
                            f"allowed: {list(handler.modes)}."
                        ),
                    }
                )
                continue

            with tempfile.TemporaryDirectory(prefix="custos-example-") as tmp_dir:
                ext = f".{lang}" if lang.isalnum() else ".txt"
                ex_file = Path(tmp_dir) / f"example_{idx}{ext}"
                ex_file.write_text(body, encoding="utf-8")
                subst = {
                    "{python}": py_bin,
                    "{mode}": mode,
                    "{example}": str(ex_file),
                    "{source_file}": rel_doc,
                    "{block_index}": str(idx),
                }
                cmd = [
                    part
                    if not any(tok in part for tok in subst)
                    else _expand_tokens(part, subst)
                    for part in handler.command
                ]
                proc = subprocess.run(
                    cmd,
                    cwd=repo_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                if proc.returncode != 0:
                    violations.append(
                        {
                            "code": "hygiene.docs_example_failed",
                            "path": rel_doc,
                            "language": lang,
                            "mode": mode,
                            "block_index": idx,
                            "message": (
                                f"{lang} example #{idx} (mode={mode}) in {rel_doc} failed: "
                                f"{(proc.stderr or proc.stdout).strip()}"
                            ),
                        }
                    )
    return violations


def _expand_tokens(template: str, subst: dict[str, str]) -> str:
    rendered = template
    for token, value in subst.items():
        rendered = rendered.replace(token, value)
    return rendered


def check_import_boundaries(
    repo_root: Path,
    *,
    attestation_key_env: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Invoke the optional ``tach`` subprocess adapter for import-boundary checks.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    attestation_key_env : str or None, default=None
        Optional custom attestation key env var to strip from the child process.

    Returns
    -------
    tuple[list[dict[str, Any]], bool]
        A pair ``(violations, is_tool_error)`` where ``is_tool_error`` is ``True``
        if ``tach`` is not installed.
    """
    tach_bin = shutil.which("tach")
    if tach_bin is None:
        return (
            [
                {
                    "code": "hygiene.tach_unavailable",
                    "message": "Optional import-boundary tool 'tach' is not installed on PATH.",
                }
            ],
            True,
        )

    proc = subprocess.run(
        [tach_bin, "check"],
        cwd=repo_root,
        env=sanitized_subprocess_env(key_env=attestation_key_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return (
            [
                {
                    "code": "hygiene.import_boundaries_failed",
                    "message": (proc.stderr or proc.stdout).strip() or "tach check failed.",
                }
            ],
            False,
        )
    return [], False


def run_hygiene(
    repo_root: Path,
    config: CustosConfig,
    *,
    docs: bool = False,
    leaks: bool = False,
    wheel: bool = False,
    examples: bool = False,
    imports: bool = False,
    base: str | None = None,
    write_receipt: str | None = None,
    attestation_key_env: str | None = None,
) -> CommandResult:
    """Run selected or configured ``custos hygiene`` checks.

    Parameters
    ----------
    repo_root : Path
        Target repository root directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    docs : bool, default=False
        Run public NumPy docstring AST verification.
    leaks : bool, default=False
        Run forbidden-regex leak scan on tracked files.
    wheel : bool, default=False
        Run isolated wheel build and import verification.
    examples : bool, default=False
        Execute fenced Python code blocks in configured documentation files.
    imports : bool, default=False
        Invoke the optional ``tach`` import-boundary adapter.
    base : str or None, default=None
        Optional base Git revision recorded as ``base_sha`` in a hygiene receipt.
    write_receipt : str or None, default=None
        Optional file path where a SHA-bound ``kind: "hygiene"`` receipt is written.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 signing key.

    Returns
    -------
    CommandResult
        Structured hygiene report with exit code ``0``, ``1``, or ``2``.
    """
    head_sha: str | None = None
    base_sha: str | None = None
    if write_receipt is not None:
        try:
            require_clean_checkout(repo_root)
            head_sha = resolve_rev(repo_root, "HEAD")
            if base is not None:
                base_sha = resolve_rev(repo_root, base)
        except GitError as exc:
            return CommandResult(
                command="hygiene",
                status="error",
                exit_code=EXIT_ERROR,
                data={},
                errors=({"code": exc.code, "message": str(exc)},),
            )

    explicit = any((docs, leaks, wheel, examples, imports))
    run_docs = docs if explicit else (config.hygiene.docstrings == "numpy")
    run_leaks = leaks if explicit else bool(config.hygiene.forbid_regex)
    run_wheel = wheel if explicit else config.hygiene.wheel_import_check
    run_examples = examples if explicit else bool(config.hygiene.docs_examples)
    run_imports = imports if explicit else config.hygiene.import_boundaries

    checks: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    has_tool_error = False

    if run_docs:
        doc_errors = check_numpy_docstrings(repo_root, config.hygiene.source_paths)
        checks["docs"] = "pass" if not doc_errors else "fail"
        errors.extend(doc_errors)

    if run_leaks:
        leak_errors = check_forbidden_patterns(repo_root, config.hygiene.forbid_regex)
        checks["leaks"] = "pass" if not leak_errors else "fail"
        errors.extend(leak_errors)

    eff_key_env = attestation_key_env or config.attestation_key_env
    if run_wheel:
        wheel_errors, wheel_tool_err = check_wheel_import(
            repo_root,
            wheel_packages=config.hygiene.wheel_packages,
            attestation_key_env=eff_key_env,
        )
        checks["wheel"] = "pass" if not wheel_errors else ("error" if wheel_tool_err else "fail")
        errors.extend(wheel_errors)
        has_tool_error = has_tool_error or wheel_tool_err

    if run_examples:
        ex_errors = check_docs_examples(
            repo_root,
            config.hygiene.docs_examples,
            example_handlers=config.hygiene.example_handlers,
            python_exe=_resolve_example_python(repo_root, config),
            attestation_key_env=eff_key_env,
        )
        checks["examples"] = "pass" if not ex_errors else "fail"
        errors.extend(ex_errors)

    if run_imports:
        imp_errors, imp_tool_err = check_import_boundaries(
            repo_root, attestation_key_env=eff_key_env
        )
        checks["imports"] = "pass" if not imp_errors else ("error" if imp_tool_err else "fail")
        errors.extend(imp_errors)
        has_tool_error = has_tool_error or imp_tool_err

    data: dict[str, Any] = {"checks": checks, "violation_count": len(errors)}
    if head_sha is not None:
        data["head_sha"] = head_sha
    if base_sha is not None:
        data["base_sha"] = base_sha

    if has_tool_error:
        result = CommandResult(
            command="hygiene",
            status="error",
            exit_code=EXIT_ERROR,
            data=data,
            errors=tuple(errors),
        )
    elif errors:
        result = CommandResult(
            command="hygiene",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )
    else:
        result = CommandResult(command="hygiene", status="pass", exit_code=EXIT_OK, data=data)

    if write_receipt is not None and head_sha is not None:
        receipt_payload: dict[str, Any] = {
            "schema_version": 1,
            "kind": "hygiene",
            "head_sha": head_sha,
            "checks": checks,
            "violation_count": len(errors),
            "status": result.status,
            "exit_code": result.exit_code,
        }
        if base_sha is not None:
            receipt_payload["base_sha"] = base_sha
        write_receipt_file(
            write_receipt,
            receipt_payload,
            key_env=attestation_key_env or config.attestation_key_env,
        )
    return result
