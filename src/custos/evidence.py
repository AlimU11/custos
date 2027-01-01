"""Non-importing AST evidence review for pytest and unittest test files."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from custos._contracts.traceability import find_affected_guarantees
from custos._git import (
    GitError,
    list_changed_status,
    require_clean_checkout,
    resolve_rev,
    show_file_at_rev,
)
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos.config import CustosConfig, glob_match

_SUPPRESSION_NAMES: frozenset[str] = frozenset(
    {"skip", "skipIf", "skipUnless", "xfail", "expectedFailure", "skipTest"}
)
_DOUBLE_NAMES: frozenset[str] = frozenset(
    {"Mock", "MagicMock", "AsyncMock", "patch", "monkeypatch"}
)


@dataclass(frozen=True)
class TestFunctionMetrics:
    """AST metrics extracted from a single ``test_*`` function or method.

    Attributes
    ----------
    name : str
        Qualified test function name (``test_foo`` or ``ClassName.test_foo``).
    assertions : int
        Total number of recognized assertion statements or calls.
    assertion_hashes : tuple[str, ...]
        Ordered SHA-256 digests of normalized assertion AST nodes.
    body_hash : str
        SHA-256 digest of the full normalized test function AST node.
    suppressions : tuple[str, ...]
        Sorted distinct suppression markers detected on or inside the test.
    doubles : tuple[str, ...]
        Sorted distinct test-double markers detected in the test signature or body.
    """

    name: str
    assertions: int
    assertion_hashes: tuple[str, ...]
    body_hash: str
    suppressions: tuple[str, ...]
    doubles: tuple[str, ...]


@dataclass(frozen=True)
class FileAstSummary:
    """Aggregated AST evidence summary for a single Python test file.

    Attributes
    ----------
    tests : dict[str, TestFunctionMetrics]
        Mapping from qualified test name to extracted ``TestFunctionMetrics``.
    total_tests : int
        Total count of discovered ``test_*`` functions and methods.
    total_assertions : int
        Total count of assertions across all discovered tests.
    suppressions : tuple[str, ...]
        Sorted distinct suppression names across the file.
    doubles : tuple[str, ...]
        Sorted distinct test-double names across the file.
    """

    tests: dict[str, TestFunctionMetrics]
    total_tests: int
    total_assertions: int
    suppressions: tuple[str, ...]
    doubles: tuple[str, ...]


def _ast_digest(node: ast.AST) -> str:
    """Compute a deterministic SHA-256 digest for an AST node without line numbers."""
    dumped = ast.dump(node, include_attributes=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()[:16]


def _dotted_name(node: ast.AST) -> str:
    """Extract a dotted identifier string from a Name, Attribute, or Call node."""
    if isinstance(node, ast.Call):
        return _dotted_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


_MIN_SELF_ASSERT_PARTS = 2


def _is_assertion_call(node: ast.Call) -> bool:
    """Return True if ``node`` represents a unittest or pytest assertion call."""
    dotted = _dotted_name(node.func)
    if not dotted:
        return False
    parts = dotted.split(".")
    leaf = parts[-1]
    if len(parts) >= _MIN_SELF_ASSERT_PARTS and parts[-2] == "self" and leaf.startswith("assert"):
        return True
    return dotted in {"pytest.raises", "pytest.warns"}


def _extract_test_metrics(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    qualified_name: str,
) -> TestFunctionMetrics:
    """Extract assertion, suppression, and test-double metrics from one test function."""
    assertion_hashes: list[str] = []
    suppressions: set[str] = set()
    doubles: set[str] = set()

    for dec in node.decorator_list:
        dotted = _dotted_name(dec)
        for token in dotted.split("."):
            if token in _SUPPRESSION_NAMES:
                suppressions.add(token)
            if token in _DOUBLE_NAMES:
                doubles.add(token)

    for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
        if arg.arg in _DOUBLE_NAMES:
            doubles.add(arg.arg)

    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            assertion_hashes.append(_ast_digest(child))
        elif isinstance(child, ast.Call):
            if _is_assertion_call(child):
                assertion_hashes.append(_ast_digest(child))
            dotted = _dotted_name(child.func)
            for token in dotted.split("."):
                if token in _SUPPRESSION_NAMES:
                    suppressions.add(token)
                if token in _DOUBLE_NAMES:
                    doubles.add(token)
        elif isinstance(child, ast.Name) and child.id in _DOUBLE_NAMES:
            doubles.add(child.id)
        elif isinstance(child, ast.Attribute) and child.attr in _DOUBLE_NAMES:
            doubles.add(child.attr)

    return TestFunctionMetrics(
        name=qualified_name,
        assertions=len(assertion_hashes),
        assertion_hashes=tuple(assertion_hashes),
        body_hash=_ast_digest(node),
        suppressions=tuple(sorted(suppressions)),
        doubles=tuple(sorted(doubles)),
    )


def analyze_python_source(source: str) -> FileAstSummary:
    """Parse Python test source via ``ast.parse`` without importing candidate modules.

    Parameters
    ----------
    source : str
        Raw Python source text read from a file or Git object.

    Returns
    -------
    FileAstSummary
        Extracted counts, assertion digests, suppressions, and test doubles.

    Raises
    ------
    SyntaxError
        If ``source`` is not valid Python syntax.
    """
    tree = ast.parse(source)
    tests: dict[str, TestFunctionMetrics] = {}

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name.startswith("test_"):
                tests[stmt.name] = _extract_test_metrics(stmt, stmt.name)
        elif isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(
                    item, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and item.name.startswith("test_"):
                    qname = f"{stmt.name}.{item.name}"
                    tests[qname] = _extract_test_metrics(item, qname)

    all_suppressions = sorted({s for m in tests.values() for s in m.suppressions})
    all_doubles = sorted({d for m in tests.values() for d in m.doubles})
    total_assertions = sum(m.assertions for m in tests.values())

    return FileAstSummary(
        tests=tests,
        total_tests=len(tests),
        total_assertions=total_assertions,
        suppressions=tuple(all_suppressions),
        doubles=tuple(all_doubles),
    )


def diff_file_summaries(
    before: FileAstSummary,
    after: FileAstSummary,
    *,
    retired_tests: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Compare two ``FileAstSummary`` snapshots and detect evidence weakening.

    Parameters
    ----------
    before : FileAstSummary
        AST summary at the base revision.
    after : FileAstSummary
        AST summary at the head revision.
    retired_tests : frozenset[str], default=frozenset()
        Test names explicitly authorized for retirement by a SHA-bound review.

    Returns
    -------
    dict[str, Any]
        Structured diff reporting removed tests, removed assertions, modified
        assertion bodies, added suppressions, added test doubles, and a
        ``weakened`` boolean flag.
    """
    removed_tests = sorted(
        name for name in before.tests if name not in after.tests and name not in retired_tests
    )
    retired_removed = sorted(
        name for name in before.tests if name not in after.tests and name in retired_tests
    )
    added_tests = sorted(name for name in after.tests if name not in before.tests)

    modified_assertion_bodies: list[str] = []
    added_suppressions: list[str] = []
    added_doubles: list[str] = []
    per_test_assertion_drop = 0
    retired_assertions = 0

    for name in sorted(before.tests):
        if name not in after.tests:
            if name in retired_tests:
                retired_assertions += before.tests[name].assertions
            else:
                per_test_assertion_drop += before.tests[name].assertions
            continue
        prev = before.tests[name]
        curr = after.tests[name]
        if curr.assertions < prev.assertions:
            per_test_assertion_drop += prev.assertions - curr.assertions
        if prev.assertion_hashes != curr.assertion_hashes:
            modified_assertion_bodies.append(name)
        new_supp = sorted(set(curr.suppressions) - set(prev.suppressions))
        added_suppressions.extend(f"{name}:{item}" for item in new_supp)
        new_dbl = sorted(set(curr.doubles) - set(prev.doubles))
        added_doubles.extend(f"{name}:{item}" for item in new_dbl)

    effective_before_assertions = before.total_assertions - retired_assertions
    removed_assertions = max(
        0,
        effective_before_assertions - after.total_assertions,
        per_test_assertion_drop,
    )
    weakened = bool(
        removed_tests
        or removed_assertions > 0
        or modified_assertion_bodies
        or added_suppressions
        or added_doubles
    )

    return {
        "before_tests": before.total_tests,
        "after_tests": after.total_tests,
        "before_assertions": before.total_assertions,
        "after_assertions": after.total_assertions,
        "removed_tests": removed_tests,
        "retired_tests": retired_removed,
        "added_tests": added_tests,
        "removed_assertions": removed_assertions,
        "modified_assertion_bodies": modified_assertion_bodies,
        "added_suppressions": added_suppressions,
        "added_doubles": added_doubles,
        "weakened": weakened,
    }


def _is_evidence_path(path: str, config: CustosConfig) -> bool:
    """Return True if ``path`` matches any configured evidence glob."""
    return any(glob_match(path, pattern) for pattern in config.evidence_paths)


def _load_retire_review(
    review_path: str,
    *,
    base_sha: str,
    head_sha: str,
) -> tuple[frozenset[str], dict[str, frozenset[str]], list[dict[str, Any]], bool]:
    """Load and validate a SHA-bound review JSON authorizing explicit test retirements."""
    path = Path(review_path)
    if not path.is_file():
        return (
            frozenset(),
            {},
            [{"code": "review.invalid", "message": f"Retirement review not found: {path}"}],
            True,
        )
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return (
            frozenset(),
            {},
            [{"code": "review.invalid", "message": f"Invalid retirement review JSON: {exc}"}],
            True,
        )
    if not isinstance(doc, dict):
        return (
            frozenset(),
            {},
            [{"code": "review.invalid", "message": "Retirement review JSON must be an object."}],
            True,
        )

    errors: list[dict[str, Any]] = []
    if doc.get("base_sha") != base_sha or doc.get("reviewed_sha") != head_sha:
        errors.append(
            {
                "code": "review.sha_mismatch",
                "message": (
                    f"Retirement review SHAs (base={doc.get('base_sha')}, "
                    f"reviewed={doc.get('reviewed_sha')}) do not match {base_sha}..{head_sha}."
                ),
            }
        )
    if doc.get("verdict") != "pass":
        errors.append(
            {
                "code": "review.not_passed",
                "message": (
                    f"Retirement review verdict must be 'pass', got {doc.get('verdict')!r}."
                ),
            }
        )
    if errors:
        return frozenset(), {}, errors, False

    raw_files = doc.get("retired_files", [])
    raw_tests = doc.get("retired_tests", {})
    if not isinstance(raw_files, list) or not all(isinstance(x, str) for x in raw_files):
        return (
            frozenset(),
            {},
            [{"code": "review.invalid", "message": "retired_files must be a list of strings."}],
            True,
        )
    if not isinstance(raw_tests, dict):
        return (
            frozenset(),
            {},
            [{"code": "review.invalid", "message": "retired_tests must be a mapping."}],
            True,
        )
    retired_files = frozenset(p.replace("\\", "/") for p in raw_files)
    retired_tests: dict[str, frozenset[str]] = {}
    for rel_path, names in raw_tests.items():
        if not isinstance(rel_path, str) or not isinstance(names, list):
            return (
                frozenset(),
                {},
                [{"code": "review.invalid", "message": "Invalid retired_tests entry."}],
                True,
            )
        retired_tests[rel_path.replace("\\", "/")] = frozenset(str(n) for n in names)
    return retired_files, retired_tests, [], False


def run_evidence(
    repo_root: Path,
    config: CustosConfig,
    *,
    base: str,
    head: str = "HEAD",
    retire_review_path: str | None = None,
    plan_path: str | None = None,
) -> CommandResult:
    """Run non-importing AST evidence review across ``base..head``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base : str
        Base Git revision.
    head : str, default="HEAD"
        Target Git revision.
    retire_review_path : str or None, default=None
        Optional path to a SHA-bound JSON verdict authorizing explicit test retirements.
    plan_path : str or None, default=None
        Optional path to ``acceptance.yaml`` (``schema_version: 2``) for reporting
        ``affected_guarantees`` when traced tests are modified or retired.

    Returns
    -------
    CommandResult
        Structured evidence report with exit code ``0`` (clean), ``1`` (weakened
        or deleted evidence), or ``2`` (dirty checkout / Git error).
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        head_sha = resolve_rev(repo_root, head)
        changes = list_changed_status(repo_root, base_sha, head_sha)
    except GitError as exc:
        return CommandResult(
            command="evidence",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    retired_files: frozenset[str] = frozenset()
    retired_tests_map: dict[str, frozenset[str]] = {}
    if retire_review_path is not None:
        retired_files, retired_tests_map, review_errors, is_tool_err = _load_retire_review(
            retire_review_path, base_sha=base_sha, head_sha=head_sha
        )
        if review_errors:
            return CommandResult(
                command="evidence",
                status="error" if is_tool_err else "fail",
                exit_code=EXIT_ERROR if is_tool_err else EXIT_FAIL,
                data={"base_sha": base_sha, "head_sha": head_sha},
                errors=tuple(review_errors),
            )

    new_files: dict[str, dict[str, Any]] = {}
    modified_files: dict[str, dict[str, Any]] = {}
    deleted_files: list[str] = []
    applied_retired_files: list[str] = []
    applied_retired_tests: dict[str, list[str]] = {}
    modified_gate_files: list[str] = []
    errors: list[dict[str, Any]] = []

    for status, path, old_path in changes:
        if not _is_evidence_path(path, config) and not (
            old_path is not None and _is_evidence_path(old_path, config)
        ):
            continue

        is_py = path.endswith(".py")
        if status == "A":
            if is_py:
                try:
                    summary = analyze_python_source(show_file_at_rev(repo_root, head_sha, path))
                except (GitError, SyntaxError) as exc:
                    return CommandResult(
                        command="evidence",
                        status="error",
                        exit_code=EXIT_ERROR,
                        data={},
                        errors=({"code": "evidence.parse_error", "message": f"{path}: {exc}"},),
                    )
                new_files[path] = {
                    "total_tests": summary.total_tests,
                    "total_assertions": summary.total_assertions,
                    "suppressions": list(summary.suppressions),
                    "doubles": list(summary.doubles),
                }
        elif status == "D":
            if path in retired_files:
                applied_retired_files.append(path)
            else:
                deleted_files.append(path)
                errors.append(
                    {
                        "code": "evidence.file_deleted",
                        "message": (
                            f"Evidence file deleted between {base_sha[:8]} "
                            f"and {head_sha[:8]}: {path}"
                        ),
                        "path": path,
                    }
                )
        elif is_py:
            source_old_path = old_path or path
            try:
                before = analyze_python_source(
                    show_file_at_rev(repo_root, base_sha, source_old_path)
                )
                after = analyze_python_source(show_file_at_rev(repo_root, head_sha, path))
            except (GitError, SyntaxError) as exc:
                return CommandResult(
                    command="evidence",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={},
                    errors=({"code": "evidence.parse_error", "message": f"{path}: {exc}"},),
                )
            file_diff = diff_file_summaries(
                before, after, retired_tests=retired_tests_map.get(path, frozenset())
            )
            modified_files[path] = file_diff
            if file_diff["retired_tests"]:
                applied_retired_tests[path] = file_diff["retired_tests"]
            if file_diff["weakened"]:
                errors.append(
                    {
                        "code": "evidence.tamper_detected",
                        "message": f"Potential test weakening detected in {path}.",
                        "path": path,
                    }
                )
        else:
            modified_gate_files.append(path)

    data: dict[str, Any] = {
        "base_sha": base_sha,
        "head_sha": head_sha,
        "new": new_files,
        "modified": modified_files,
        "deleted": deleted_files,
        "retired": {
            "files": sorted(applied_retired_files),
            "tests": applied_retired_tests,
        },
        "modified_gate_files": modified_gate_files,
    }

    if plan_path is not None:
        acc_file = Path(plan_path)
        if not acc_file.is_absolute():
            acc_file = repo_root / acc_file
        if not acc_file.is_file():
            return CommandResult(
                command="evidence",
                status="error",
                exit_code=EXIT_ERROR,
                data={"base_sha": base_sha, "head_sha": head_sha},
                errors=(
                    {
                        "code": "plan.acceptance_missing",
                        "message": f"Acceptance plan not found: {acc_file}",
                    },
                ),
            )
        try:
            acc_doc = yaml.safe_load(acc_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            return CommandResult(
                command="evidence",
                status="error",
                exit_code=EXIT_ERROR,
                data={"base_sha": base_sha, "head_sha": head_sha},
                errors=({"code": "plan.acceptance_invalid", "message": str(exc)},),
            )
        if isinstance(acc_doc, dict) and isinstance(acc_doc.get("requirements"), dict):
            changed_paths_set = set(deleted_files) | set(applied_retired_files)
            changed_tests_map: dict[str, set[str]] = {}
            for rel_path, fdiff in modified_files.items():
                touched: set[str] = set()
                touched.update(fdiff.get("removed_tests", []))
                touched.update(fdiff.get("retired_tests", []))
                touched.update(fdiff.get("modified_assertion_bodies", []))
                touched.update(s.split(":", 1)[0] for s in fdiff.get("added_suppressions", []))
                touched.update(d.split(":", 1)[0] for d in fdiff.get("added_doubles", []))
                if touched:
                    changed_tests_map[rel_path] = touched
            data["affected_guarantees"] = find_affected_guarantees(
                acc_doc, changed_paths_set, changed_tests_map
            )

    if errors:
        return CommandResult(
            command="evidence",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=tuple(errors),
        )

    return CommandResult(
        command="evidence",
        status="pass",
        exit_code=EXIT_OK,
        data=data,
    )
