"""Non-importing AST discovery and drift checking for frozen test dependencies."""

from __future__ import annotations

import ast
import hashlib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable


def _ast_digest(node: ast.AST) -> str:
    """Compute a deterministic SHA-256 digest of an AST node without line metadata."""
    return hashlib.sha256(ast.dump(node, include_attributes=False).encode("utf-8")).hexdigest()


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Call):
        return _dotted_name(node.func)
    return ""


def _fixture_alias(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """Return the fixture name if ``node`` has a ``@pytest.fixture`` decorator, else ``None``."""
    for dec in node.decorator_list:
        dotted = _dotted_name(dec)
        if dotted == "fixture" or dotted.endswith(".fixture"):
            if isinstance(dec, ast.Call):
                for kw in dec.keywords:
                    if (
                        kw.arg == "name"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                    ):
                        return kw.value.value
            return node.name
    return None


def _parse_module_symbols(
    source: str,
) -> tuple[
    dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
    dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
    dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
]:
    """Return ``(tests, fixtures_by_name, helpers_by_name)`` for a Python module."""
    tree = ast.parse(source)
    tests: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    fixtures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    helpers: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fix_name = _fixture_alias(stmt)
            if fix_name is not None:
                fixtures[fix_name] = stmt
            elif stmt.name.startswith("test_"):
                tests[stmt.name] = stmt
            else:
                helpers[stmt.name] = stmt
        elif isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name.startswith("test_")
                ):
                    tests[f"{stmt.name}.{item.name}"] = item
    return tests, fixtures, helpers


def _ancestor_conftest_paths(rel_path: str) -> list[str]:
    """Return ancestor ``conftest.py`` POSIX paths ordered nearest-first."""
    parent = PurePosixPath(rel_path.replace("\\", "/")).parent
    candidates: list[str] = []
    cur = parent
    while True:
        conftest = "conftest.py" if str(cur) in ("", ".") else f"{cur.as_posix()}/conftest.py"
        candidates.append(conftest)
        if str(cur) in ("", "."):
            break
        cur = cur.parent
    return candidates


def _param_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [
        arg.arg
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
        if arg.arg not in ("self", "cls")
    ]


def _called_local_names(node: ast.AST) -> list[str]:
    return [
        child.func.id
        for child in ast.walk(node)
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
    ]


def collect_frozen_dependencies(
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    read_source: Callable[[str], str | None],
) -> dict[str, dict[str, dict[str, str]]]:
    """Discover local helpers and pytest fixtures referenced by frozen tests.

    Parameters
    ----------
    frozen_inventory : dict[str, dict[str, dict[str, Any]]]
        Frozen test inventory mapping relative file paths to frozen test names.
    read_source : Callable[[str], str | None]
        Callback returning UTF-8 Python source for a relative POSIX path at ``PLAN``,
        or ``None`` if the file does not exist.

    Returns
    -------
    dict[str, dict[str, dict[str, str]]]
        Mapping ``rel_path -> {symbol_name: {"kind": "fixture"|"helper", "body_hash": ...}}``.
    """
    parsed_cache: dict[
        str,
        tuple[
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ]
        | None,
    ] = {}

    def _get_parsed(
        path: str,
    ) -> (
        tuple[
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ]
        | None
    ):
        if path in parsed_cache:
            return parsed_cache[path]
        src = read_source(path)
        if src is None:
            parsed_cache[path] = None
            return None
        try:
            parsed = _parse_module_symbols(src)
        except SyntaxError:
            parsed = None
        parsed_cache[path] = parsed
        return parsed

    deps: dict[str, dict[str, dict[str, str]]] = {}
    visited: set[tuple[str, str]] = set()

    def _record_and_walk(
        origin_path: str,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        *,
        is_entry: bool = False,
        kind: str = "",
        symbol_name: str = "",
    ) -> None:
        if not is_entry:
            key = (origin_path, symbol_name)
            if key in visited:
                return
            visited.add(key)
            deps.setdefault(origin_path, {})[symbol_name] = {
                "kind": kind,
                "body_hash": _ast_digest(node),
            }

        parsed = _get_parsed(origin_path)
        if parsed is None:
            return
        _tests, mod_fixtures, mod_helpers = parsed

        for called in _called_local_names(node):
            helper_node = mod_helpers.get(called)
            if helper_node is not None:
                _record_and_walk(
                    origin_path,
                    helper_node,
                    kind="helper",
                    symbol_name=called,
                )

        conftest_paths = _ancestor_conftest_paths(origin_path)
        for pname in _param_names(node):
            if pname in mod_fixtures:
                _record_and_walk(
                    origin_path,
                    mod_fixtures[pname],
                    kind="fixture",
                    symbol_name=pname,
                )
                continue
            for cf_path in conftest_paths:
                cf_parsed = _get_parsed(cf_path)
                if cf_parsed is None:
                    continue
                _cf_tests, cf_fixtures, _cf_helpers = cf_parsed
                if pname in cf_fixtures:
                    _record_and_walk(
                        cf_path,
                        cf_fixtures[pname],
                        kind="fixture",
                        symbol_name=pname,
                    )
                    break

    for rel_path, test_map in sorted(frozen_inventory.items()):
        parsed = _get_parsed(rel_path)
        if parsed is None:
            continue
        tests, _fixtures, _helpers = parsed
        for test_name in sorted(test_map):
            fn_node = tests.get(test_name)
            if fn_node is not None:
                _record_and_walk(rel_path, fn_node, is_entry=True)

    return {path: dict(sorted(syms.items())) for path, syms in sorted(deps.items())}


def check_frozen_dependencies(
    frozen_dependencies: dict[str, dict[str, dict[str, Any]]],
    read_source: Callable[[str], str | None],
) -> list[dict[str, Any]]:
    """Verify every frozen helper and fixture remains present and unmodified.

    Parameters
    ----------
    frozen_dependencies : dict[str, dict[str, dict[str, Any]]]
        Frozen dependency inventory reconstructed from ``PLAN``.
    read_source : Callable[[str], str | None]
        Callback returning UTF-8 Python source for a relative POSIX path at ``HEAD``,
        or ``None`` if the file is missing.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error code ``plan.frozen_dependency_modified``.
    """
    violations: list[dict[str, Any]] = []
    for rel_path, symbols in sorted(frozen_dependencies.items()):
        source = read_source(rel_path)
        if source is None:
            violations.append(
                {
                    "code": "plan.frozen_dependency_modified",
                    "path": rel_path,
                    "message": f"Frozen dependency file is missing at HEAD: {rel_path}.",
                }
            )
            continue
        try:
            _tests, fixtures, helpers = _parse_module_symbols(source)
        except SyntaxError as exc:
            violations.append(
                {
                    "code": "plan.frozen_dependency_modified",
                    "path": rel_path,
                    "message": (
                        f"Frozen dependency file failed to parse at HEAD: {rel_path} ({exc})."
                    ),
                }
            )
            continue

        for sym_name, expected in sorted(symbols.items()):
            kind = str(expected.get("kind", "helper"))
            expected_hash = expected.get("body_hash")
            current_node = fixtures.get(sym_name) if kind == "fixture" else helpers.get(sym_name)
            if current_node is None:
                violations.append(
                    {
                        "code": "plan.frozen_dependency_modified",
                        "path": rel_path,
                        "symbol": sym_name,
                        "kind": kind,
                        "message": (
                            f"Frozen {kind} '{sym_name}' was deleted from {rel_path} after PLAN."
                        ),
                    }
                )
                continue
            if _ast_digest(current_node) != expected_hash:
                violations.append(
                    {
                        "code": "plan.frozen_dependency_modified",
                        "path": rel_path,
                        "symbol": sym_name,
                        "kind": kind,
                        "message": (
                            f"Frozen {kind} '{sym_name}' in {rel_path} was modified after PLAN."
                        ),
                    }
                )
    return violations


def collect_frozen_dependency_bindings(
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    read_source: Callable[[str], str | None],
) -> dict[str, dict[tuple[str, str], str]]:
    """Resolve per-test dependency bindings ``(kind, symbol_name) -> definition_path``.

    Parameters
    ----------
    frozen_inventory : dict[str, dict[str, dict[str, Any]]]
        Frozen test inventory mapping relative file paths to frozen test names.
    read_source : Callable[[str], str | None]
        Callback returning UTF-8 Python source for a relative POSIX path, or ``None``.

    Returns
    -------
    dict[str, dict[tuple[str, str], str]]
        Mapping ``"rel_path::test_name" -> {(kind, symbol_name): resolved_path}``.
    """
    parsed_cache: dict[
        str,
        tuple[
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ]
        | None,
    ] = {}

    def _get_parsed(
        path: str,
    ) -> (
        tuple[
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
            dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
        ]
        | None
    ):
        if path in parsed_cache:
            return parsed_cache[path]
        src = read_source(path)
        if src is None:
            parsed_cache[path] = None
            return None
        try:
            parsed = _parse_module_symbols(src)
        except SyntaxError:
            parsed = None
        parsed_cache[path] = parsed
        return parsed

    bindings: dict[str, dict[tuple[str, str], str]] = {}

    for rel_path, test_map in sorted(frozen_inventory.items()):
        parsed = _get_parsed(rel_path)
        if parsed is None:
            continue
        tests, _fixtures, _helpers = parsed
        for test_name in sorted(test_map):
            fn_node = tests.get(test_name)
            if fn_node is None:
                continue
            tid = f"{rel_path}::{test_name}"
            test_bindings: dict[tuple[str, str], str] = {}
            visited: set[tuple[str, str]] = set()

            def _walk(
                origin_path: str,
                node: ast.FunctionDef | ast.AsyncFunctionDef,
                *,
                is_entry: bool = False,
                kind: str = "",
                symbol_name: str = "",
                _bindings: dict[tuple[str, str], str] = test_bindings,
                _visited: set[tuple[str, str]] = visited,
            ) -> None:
                if not is_entry:
                    key = (origin_path, symbol_name)
                    if key in _visited:
                        return
                    _visited.add(key)
                    _bindings.setdefault((kind, symbol_name), origin_path)

                mod_parsed = _get_parsed(origin_path)
                if mod_parsed is None:
                    return
                _t, mod_fixtures, mod_helpers = mod_parsed

                for called in _called_local_names(node):
                    helper_node = mod_helpers.get(called)
                    if helper_node is not None:
                        _walk(
                            origin_path,
                            helper_node,
                            kind="helper",
                            symbol_name=called,
                        )

                conftest_paths = _ancestor_conftest_paths(origin_path)
                for pname in _param_names(node):
                    if pname in mod_fixtures:
                        _walk(
                            origin_path,
                            mod_fixtures[pname],
                            kind="fixture",
                            symbol_name=pname,
                        )
                        continue
                    for cf_path in conftest_paths:
                        cf_parsed = _get_parsed(cf_path)
                        if cf_parsed is None:
                            continue
                        _cf_t, cf_fixtures, _cf_h = cf_parsed
                        if pname in cf_fixtures:
                            _walk(
                                cf_path,
                                cf_fixtures[pname],
                                kind="fixture",
                                symbol_name=pname,
                            )
                            break

            _walk(rel_path, fn_node, is_entry=True)
            if test_bindings:
                bindings[tid] = test_bindings

    return bindings


def check_frozen_dependency_bindings(
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    read_plan_source: Callable[[str], str | None],
    read_head_source: Callable[[str], str | None],
) -> list[dict[str, Any]]:
    """Detect frozen fixtures or helpers rebound to a different definition path at ``HEAD``.

    Parameters
    ----------
    frozen_inventory : dict[str, dict[str, dict[str, Any]]]
        Frozen test inventory reconstructed from ``PLAN``.
    read_plan_source : Callable[[str], str | None]
        Callback returning UTF-8 Python source at ``PLAN``, or ``None``.
    read_head_source : Callable[[str], str | None]
        Callback returning UTF-8 Python source at ``HEAD``, or ``None``.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error code ``plan.frozen_dependency_rebound``.
    """
    plan_bindings = collect_frozen_dependency_bindings(frozen_inventory, read_plan_source)
    head_bindings = collect_frozen_dependency_bindings(frozen_inventory, read_head_source)

    violations: list[dict[str, Any]] = []
    for tid, expected_map in sorted(plan_bindings.items()):
        observed_map = head_bindings.get(tid, {})
        for (kind, sym_name), expected_path in sorted(expected_map.items()):
            observed_path = observed_map.get((kind, sym_name))
            if observed_path is not None and observed_path != expected_path:
                violations.append(
                    {
                        "code": "plan.frozen_dependency_rebound",
                        "test": tid,
                        "symbol": sym_name,
                        "kind": kind,
                        "expected": f"{expected_path}::{sym_name}",
                        "observed": f"{observed_path}::{sym_name}",
                        "message": (
                            f"Frozen {kind} '{sym_name}' for {tid} was rebound from "
                            f"{expected_path}::{sym_name} to "
                            f"{observed_path}::{sym_name} after PLAN."
                        ),
                    }
                )
    return violations
