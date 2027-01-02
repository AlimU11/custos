"""Plan freezing, AST inventory reconstruction from Git, and frozen-test verification."""

from __future__ import annotations

import ast
import copy
import io
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import yaml

from custos._adapters.pytest import collect_pytest_nodeids, parse_junit_instance_outcomes
from custos._contracts.dependencies import (
    check_frozen_dependencies,
    check_frozen_dependency_bindings,
    collect_frozen_dependencies,
)
from custos._contracts.profiles import ProfileError, load_profile
from custos._contracts.traceability import validate_traceability
from custos._git import (
    GitError,
    is_ancestor,
    list_changed_files,
    list_changed_status,
    require_clean_checkout,
    resolve_rev,
    show_file_at_rev,
)
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.receipts import sanitized_subprocess_env
from custos.config import (
    CustosConfig,
    RiskDowngradeError,
    glob_match,
    resolve_effective_tier,
    tier_rank,
)
from custos.evidence import analyze_python_source

_TIER_R2_RANK = 2
_PROTECTED_ACCEPTANCE_KEYS: tuple[str, ...] = (
    "schema_version",
    "profile",
    "risk_tier",
    "dimensions",
    "requirements",
    "obligations",
    "frozen_instances",
    "frozen_dependencies",
    "red_phase",
    "allow_empty_reason",
)
_PARAMETRIZE_MIN_ARGS = 2


def _find_test_ast_node(
    source: str,
    test_name: str,
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    tree = ast.parse(source)
    if "." in test_name:
        cls_name, fn_name = test_name.split(".", 1)
        for stmt in tree.body:
            if isinstance(stmt, ast.ClassDef) and stmt.name == cls_name:
                for item in stmt.body:
                    if isinstance(
                        item, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ) and item.name == fn_name:
                        return item
        return None
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == test_name:
            return stmt
    return None


def _is_parametrize_decorator(dec: ast.expr) -> bool:
    if not isinstance(dec, ast.Call):
        return False
    parts: list[str] = []
    cur: ast.expr = dec.func
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    dotted = ".".join(reversed(parts))
    return dotted.endswith("mark.parametrize") or dotted == "parametrize"


def _is_literal_ast(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return isinstance(node.operand, ast.Constant)
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(_is_literal_ast(el) for el in node.elts)
    if isinstance(node, ast.Dict):
        return all(
            (k is None or _is_literal_ast(k)) and _is_literal_ast(v)
            for k, v in zip(node.keys, node.values, strict=True)
        )
    return False


def _is_append_only_literal_seq(plan_node: ast.expr, head_node: ast.expr) -> bool:
    if not isinstance(plan_node, (ast.List, ast.Tuple)) or not isinstance(
        head_node, (ast.List, ast.Tuple)
    ):
        return False
    if len(head_node.elts) < len(plan_node.elts):
        return False
    if not all(_is_literal_ast(el) for el in plan_node.elts) or not all(
        _is_literal_ast(el) for el in head_node.elts
    ):
        return False
    return all(
        ast.dump(plan_node.elts[i], include_attributes=False)
        == ast.dump(head_node.elts[i], include_attributes=False)
        for i in range(len(plan_node.elts))
    )


def _is_append_only_parametrize_call(plan_dec: ast.expr, head_dec: ast.expr) -> bool:
    if not isinstance(plan_dec, ast.Call) or not isinstance(head_dec, ast.Call):
        return False
    if len(plan_dec.args) < _PARAMETRIZE_MIN_ARGS or len(head_dec.args) < _PARAMETRIZE_MIN_ARGS:
        return False
    if ast.dump(plan_dec.func, include_attributes=False) != ast.dump(
        head_dec.func, include_attributes=False
    ):
        return False
    if ast.dump(plan_dec.args[0], include_attributes=False) != ast.dump(
        head_dec.args[0], include_attributes=False
    ):
        return False
    if not _is_append_only_literal_seq(plan_dec.args[1], head_dec.args[1]):
        return False
    if len(plan_dec.args) != len(head_dec.args):
        return False
    plan_kw = {kw.arg: kw.value for kw in plan_dec.keywords}
    head_kw = {kw.arg: kw.value for kw in head_dec.keywords}
    if set(plan_kw) != set(head_kw):
        return False
    for key, p_val in plan_kw.items():
        h_val = head_kw[key]
        if key == "ids":
            if not _is_append_only_literal_seq(p_val, h_val):
                return False
        elif ast.dump(p_val, include_attributes=False) != ast.dump(
            h_val, include_attributes=False
        ):
            return False
    return True


def _is_append_only_parametrize_extension(
    plan_source: str,
    head_source: str,
    test_name: str,
) -> bool:
    """Return True if ``test_name`` only appended literal items to ``@pytest.mark.parametrize``."""
    try:
        plan_fn = _find_test_ast_node(plan_source, test_name)
        head_fn = _find_test_ast_node(head_source, test_name)
    except SyntaxError:
        return False
    if plan_fn is None or head_fn is None or type(plan_fn) is not type(head_fn):
        return False

    plan_param_decs = [d for d in plan_fn.decorator_list if _is_parametrize_decorator(d)]
    head_param_decs = [d for d in head_fn.decorator_list if _is_parametrize_decorator(d)]
    if not plan_param_decs or len(plan_param_decs) != len(head_param_decs):
        return False

    plan_stripped = copy.deepcopy(plan_fn)
    head_stripped = copy.deepcopy(head_fn)
    plan_stripped.decorator_list = [
        d for d in plan_fn.decorator_list if not _is_parametrize_decorator(d)
    ]
    head_stripped.decorator_list = [
        d for d in head_fn.decorator_list if not _is_parametrize_decorator(d)
    ]
    if ast.dump(plan_stripped, include_attributes=False) != ast.dump(
        head_stripped, include_attributes=False
    ):
        return False

    return all(
        _is_append_only_parametrize_call(p_dec, h_dec)
        for p_dec, h_dec in zip(plan_param_decs, head_param_decs, strict=True)
    )


def resolve_trusted_acceptance_doc(
    repo_root: Path,
    *,
    plan_sha: str | None,
    acceptance_doc: dict[str, Any] | None,
    change: str | None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Reconstruct ``acceptance.yaml`` from Git at ``PLAN`` and detect post-PLAN tampering.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    plan_sha : str or None
        Resolved ``PLAN`` commit SHA.
    acceptance_doc : dict[str, Any] or None
        Working-tree ``acceptance.yaml`` mapping.
    change : str or None
        Active OpenSpec change name.

    Returns
    -------
    tuple[dict[str, Any] | None, list[dict[str, Any]]]
        ``(trusted_acceptance_doc, tamper_errors)``.
    """
    if plan_sha is None or change is None:
        return acceptance_doc, []

    rel_acc = f"openspec/changes/{change}/acceptance.yaml"
    try:
        git_text = show_file_at_rev(repo_root, plan_sha, rel_acc)
        git_doc = yaml.safe_load(git_text)
    except (GitError, yaml.YAMLError):
        return acceptance_doc, []

    if not isinstance(git_doc, dict):
        return acceptance_doc, []

    errors: list[dict[str, Any]] = []
    if acceptance_doc is not None:
        errors.extend(
            {
                "code": "plan.acceptance_tampered",
                "field": key,
                "message": (
                    f"acceptance.yaml field '{key}' was modified after PLAN ({plan_sha[:8]})."
                ),
            }
            for key in _PROTECTED_ACCEPTANCE_KEYS
            if acceptance_doc.get(key) != git_doc.get(key)
        )
    return git_doc, errors


def resolve_frozen_plan_tier(
    repo_root: Path,
    *,
    acceptance_doc: dict[str, Any] | None,
    frozen_arg: str | None,
    change: str | None,
    declared_tier: str | None,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Read the frozen ``PLAN`` ``risk_tier`` from Git and detect tier downgrades.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    acceptance_doc : dict[str, Any] or None
        Working-tree ``acceptance.yaml`` mapping.
    frozen_arg : str or None
        Optional explicit ``--frozen`` revision argument.
    change : str or None
        Optional active OpenSpec change name.
    declared_tier : str or None
        Optional explicit CLI ``--tier`` argument.

    Returns
    -------
    tuple[str | None, list[dict[str, Any]]]
        ``(frozen_tier, downgrade_errors)``.
    """
    plan_ref = frozen_arg
    if plan_ref is None and acceptance_doc is not None:
        raw_plan = acceptance_doc.get("plan_sha")
        if isinstance(raw_plan, str) and raw_plan.strip():
            plan_ref = raw_plan.strip()

    if plan_ref is None or change is None:
        return None, []

    try:
        plan_sha = resolve_rev(repo_root, plan_ref)
    except GitError:
        return None, []

    rel_acc = f"openspec/changes/{change}/acceptance.yaml"
    try:
        git_doc = yaml.safe_load(show_file_at_rev(repo_root, plan_sha, rel_acc))
    except (GitError, yaml.YAMLError):
        return None, []

    if not isinstance(git_doc, dict):
        return None, []

    raw_frozen_tier = git_doc.get("risk_tier")
    if not isinstance(raw_frozen_tier, str):
        return None, []
    frozen_tier = raw_frozen_tier
    frozen_rank = tier_rank(frozen_tier)

    errors: list[dict[str, Any]] = []
    if declared_tier is not None and tier_rank(declared_tier) < frozen_rank:
        errors.append(
            {
                "code": "risk.frozen_tier_downgrade",
                "frozen_tier": frozen_tier,
                "declared_tier": declared_tier,
                "message": (
                    f"Declared tier {declared_tier} cannot downgrade frozen PLAN tier "
                    f"{frozen_tier} ({plan_sha[:8]})."
                ),
            }
        )
    if acceptance_doc is not None:
        wt_tier = acceptance_doc.get("risk_tier")
        if isinstance(wt_tier, str) and tier_rank(wt_tier) < frozen_rank:
            errors.append(
                {
                    "code": "risk.frozen_tier_downgrade",
                    "frozen_tier": frozen_tier,
                    "declared_tier": wt_tier,
                    "message": (
                        f"Working-tree acceptance.yaml risk_tier ({wt_tier}) cannot downgrade "
                        f"frozen PLAN tier {frozen_tier} ({plan_sha[:8]})."
                    ),
                }
            )
    return frozen_tier, errors


def _resolve_plan_python(repo_root: Path, config: CustosConfig, override: str | None) -> Path:
    """Resolve the Python interpreter for pytest instance collection during ``plan``."""
    explicit = override or config.runner_python
    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        return Path(os.path.abspath(candidate))  # noqa: PTH100
    for rel in (Path(".venv/Scripts/python.exe"), Path(".venv/bin/python")):
        venv_py = repo_root / rel
        if venv_py.is_file():
            return Path(os.path.abspath(venv_py))  # noqa: PTH100
    return Path(os.path.abspath(sys.executable))  # noqa: PTH100


def resolve_trusted_frozen_instances(
    repo_root: Path,
    *,
    plan_sha: str | None,
    acceptance_doc: dict[str, Any] | None,
    change: str | None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Resolve ``frozen_instances`` from Git at ``PLAN`` when available, or from ``acceptance_doc``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    plan_sha : str or None
        Resolved ``PLAN`` commit SHA.
    acceptance_doc : dict[str, Any] or None
        Parsed ``acceptance.yaml`` mapping from the working tree.
    change : str or None
        Active OpenSpec change name.

    Returns
    -------
    tuple[list[str], list[dict[str, Any]]]
        ``(frozen_instances, tamper_errors)``.
    """
    errors: list[dict[str, Any]] = []
    doc_instances: list[str] = []
    if acceptance_doc is not None and isinstance(acceptance_doc.get("frozen_instances"), list):
        doc_instances = [str(x).replace("\\", "/") for x in acceptance_doc["frozen_instances"]]

    if plan_sha is not None and change is not None:
        rel_acc = f"openspec/changes/{change}/acceptance.yaml"
        try:
            git_text = show_file_at_rev(repo_root, plan_sha, rel_acc)
            git_doc = yaml.safe_load(git_text)
        except (GitError, yaml.YAMLError):
            git_doc = None
        if isinstance(git_doc, dict) and isinstance(git_doc.get("frozen_instances"), list):
            git_instances = sorted(str(x).replace("\\", "/") for x in git_doc["frozen_instances"])
            if sorted(doc_instances) != git_instances:
                errors.append(
                    {
                        "code": "plan.acceptance_tampered",
                        "message": (
                            f"acceptance.yaml frozen_instances does not match Git object at PLAN "
                            f"({plan_sha[:8]})."
                        ),
                    }
                )
            return git_instances, errors

    return sorted(set(doc_instances)), errors


def collect_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    base_sha: str,
    plan_sha: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Build an AST inventory of ``test_*`` functions changed in ``base_sha..plan_sha``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base_sha : str
        Base commit SHA.
    plan_sha : str
        Plan commit SHA.

    Returns
    -------
    dict[str, dict[str, dict[str, Any]]]
        Mapping of relative test file paths to frozen ``test_*`` AST metrics.
    """
    inventory: dict[str, dict[str, dict[str, Any]]] = {}
    for status, path, _old in list_changed_status(repo_root, base_sha, plan_sha):
        if status == "D" or not path.endswith(".py"):
            continue
        if not any(glob_match(path, pattern) for pattern in config.evidence_paths):
            continue
        summary = analyze_python_source(show_file_at_rev(repo_root, plan_sha, path))
        if not summary.tests:
            continue
        inventory[path] = {
            name: {
                "body_hash": metrics.body_hash,
                "assertions": metrics.assertions,
                "assertion_hashes": list(metrics.assertion_hashes),
                "suppressions": list(metrics.suppressions),
            }
            for name, metrics in sorted(summary.tests.items())
        }
    return inventory


def check_frozen_tests(
    repo_root: Path,
    head_sha: str,
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    *,
    plan_sha: str | None = None,
) -> list[dict[str, Any]]:
    """Verify every frozen ``test_*`` remains present and unmodified at ``head_sha``.

    Permits strictly append-only literal additions to ``@pytest.mark.parametrize``
    when ``plan_sha`` is supplied and all prior parameter values and the function
    body remain identical.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    head_sha : str
        Target commit SHA.
    frozen_inventory : dict[str, dict[str, dict[str, Any]]]
        Trusted frozen test inventory reconstructed from ``PLAN``.
    plan_sha : str or None, default=None
        Optional ``PLAN`` commit SHA used to check static append-only
        ``@pytest.mark.parametrize`` extensions.

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error code ``plan.frozen_test_modified``.
    """
    violations: list[dict[str, Any]] = []
    for rel_path, frozen_tests in sorted(frozen_inventory.items()):
        try:
            source = show_file_at_rev(repo_root, head_sha, rel_path)
            summary = analyze_python_source(source)
        except (GitError, SyntaxError) as exc:
            violations.append(
                {
                    "code": "plan.frozen_test_modified",
                    "message": (
                        f"Frozen test file missing or unreadable at {head_sha[:8]}: "
                        f"{rel_path} ({exc})"
                    ),
                    "path": rel_path,
                }
            )
            continue

        plan_source: str | None = None
        if plan_sha is not None:
            try:
                plan_source = show_file_at_rev(repo_root, plan_sha, rel_path)
            except GitError:
                plan_source = None

        for test_name, expected in sorted(frozen_tests.items()):
            current = summary.tests.get(test_name)
            if current is None:
                violations.append(
                    {
                        "code": "plan.frozen_test_modified",
                        "message": f"Frozen test '{test_name}' was deleted from {rel_path}.",
                        "path": rel_path,
                        "test": test_name,
                    }
                )
                continue
            if current.body_hash != expected.get("body_hash"):
                is_append_only_param = plan_source is not None and (
                    _is_append_only_parametrize_extension(plan_source, source, test_name)
                )
                if not is_append_only_param:
                    violations.append(
                        {
                            "code": "plan.frozen_test_modified",
                            "message": (
                                f"Frozen test '{test_name}' in {rel_path} was modified after PLAN."
                            ),
                            "path": rel_path,
                            "test": test_name,
                        }
                    )
                    continue
            expected_supp = set(expected.get("suppressions", []))
            added_supp = sorted(set(current.suppressions) - expected_supp)
            if added_supp:
                violations.append(
                    {
                        "code": "plan.frozen_test_modified",
                        "message": (
                            f"Frozen test '{test_name}' in {rel_path} added "
                            f"suppressions: {added_supp}"
                        ),
                        "path": rel_path,
                        "test": test_name,
                    }
                )
    return violations


def resolve_trusted_frozen_inventory(
    repo_root: Path,
    config: CustosConfig,
    *,
    base_sha: str,
    head_sha: str,
    acceptance_doc: dict[str, Any] | None,
    frozen_arg: str | None,
    change: str | None = None,
) -> tuple[dict[str, dict[str, dict[str, Any]]] | None, str | None, list[dict[str, Any]], bool]:
    """Reconstruct frozen test inventory from Git objects at PLAN and check ancestry/tampering.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    base_sha : str
        Resolved ``BASE`` commit SHA.
    head_sha : str
        Resolved ``HEAD`` commit SHA.
    acceptance_doc : dict[str, Any] or None
        Parsed ``acceptance.yaml`` mapping, if present.
    frozen_arg : str or None
        Optional explicit ``--frozen`` revision argument.
    change : str or None, default=None
        Optional active OpenSpec change name for Git ``acceptance.yaml`` lookup at ``PLAN``.

    Returns
    -------
    tuple[dict[str, dict[str, dict[str, Any]]] | None, str | None, list[dict[str, Any]], bool]
        ``(trusted_inventory, plan_sha, errors, is_tool_error)``.
    """
    errors: list[dict[str, Any]] = []
    try:
        if not is_ancestor(repo_root, base_sha, head_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"BASE ({base_sha[:8]}) is not an ancestor of HEAD ({head_sha[:8]})."
                    ),
                }
            )
    except GitError as exc:
        return None, None, [{"code": exc.code, "message": str(exc)}], True

    raw_doc_plan = (
        (acceptance_doc.get("expectations_sha") or acceptance_doc.get("plan_sha"))
        if acceptance_doc is not None
        else None
    )
    doc_plan_sha: str | None = None
    if isinstance(raw_doc_plan, str) and raw_doc_plan.strip():
        try:
            doc_plan_sha = resolve_rev(repo_root, raw_doc_plan.strip())
        except GitError as exc:
            return None, None, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    explicit_plan_sha: str | None = None
    if frozen_arg is not None:
        try:
            explicit_plan_sha = resolve_rev(repo_root, frozen_arg)
        except GitError as exc:
            return None, None, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    plan_sha = explicit_plan_sha or doc_plan_sha
    if plan_sha is None:
        return None, None, errors, False

    if (
        explicit_plan_sha is not None
        and doc_plan_sha is not None
        and explicit_plan_sha != doc_plan_sha
    ):
        # Allow the standard two-commit PLAN workflow:
        # BASE -> expectations_sha (tests) -> explicit_plan_sha (committed acceptance.yaml) -> HEAD
        # when acceptance.yaml exists at explicit_plan_sha and frozen tests did not change.
        valid_committed_plan = False
        if change is not None:
            rel_acc = f"openspec/changes/{change}/acceptance.yaml"
            try:
                show_file_at_rev(repo_root, explicit_plan_sha, rel_acc)
                if (
                    is_ancestor(repo_root, base_sha, doc_plan_sha)
                    and is_ancestor(repo_root, doc_plan_sha, explicit_plan_sha)
                    and collect_frozen_inventory(repo_root, config, base_sha, doc_plan_sha)
                    == collect_frozen_inventory(repo_root, config, base_sha, explicit_plan_sha)
                ):
                    valid_committed_plan = True
            except (GitError, SyntaxError):
                valid_committed_plan = False
        if not valid_committed_plan:
            errors.append(
                {
                    "code": "plan.acceptance_tampered",
                    "message": (
                        f"acceptance.yaml plan_sha ({doc_plan_sha[:8]}) does not match "
                        f"--frozen PLAN ({explicit_plan_sha[:8]})."
                    ),
                }
            )

    if acceptance_doc is not None:
        raw_doc_base = acceptance_doc.get("base_sha")
        if isinstance(raw_doc_base, str) and raw_doc_base.strip():
            try:
                doc_base_sha = resolve_rev(repo_root, raw_doc_base.strip())
            except GitError:
                doc_base_sha = raw_doc_base.strip()
            if doc_base_sha != base_sha:
                errors.append(
                    {
                        "code": "plan.acceptance_tampered",
                        "message": (
                            f"acceptance.yaml base_sha ({doc_base_sha[:8]}) does not match "
                            f"BASE ({base_sha[:8]})."
                        ),
                    }
                )

    try:
        if not is_ancestor(repo_root, base_sha, plan_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"BASE ({base_sha[:8]}) is not an ancestor of PLAN ({plan_sha[:8]})."
                    ),
                }
            )
        if not is_ancestor(repo_root, plan_sha, head_sha):
            errors.append(
                {
                    "code": "plan.invalid_ancestry",
                    "message": (
                        f"PLAN ({plan_sha[:8]}) is not an ancestor of HEAD ({head_sha[:8]})."
                    ),
                }
            )
        trusted_inventory = collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
    except (GitError, SyntaxError) as exc:
        return None, plan_sha, [{"code": "plan.frozen_invalid", "message": str(exc)}], True

    if (
        acceptance_doc is not None
        and isinstance(acceptance_doc.get("frozen_tests"), dict)
        and acceptance_doc["frozen_tests"] != trusted_inventory
    ):
        errors.append(
            {
                "code": "plan.acceptance_tampered",
                "message": (
                    f"acceptance.yaml frozen_tests does not match Git objects at PLAN "
                    f"({plan_sha[:8]})."
                ),
            }
        )

    return trusted_inventory, plan_sha, errors, False


def check_frozen_dependencies_at_rev(
    repo_root: Path,
    head_sha: str,
    frozen_dependencies: dict[str, dict[str, dict[str, Any]]],
    *,
    plan_sha: str | None = None,
    frozen_inventory: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Verify frozen helpers and fixtures remain unmodified and unbound-changed at ``head_sha``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    head_sha : str
        Target commit SHA.
    frozen_dependencies : dict[str, dict[str, dict[str, Any]]]
        Frozen dependency inventory from ``PLAN``.
    plan_sha : str or None, default=None
        Optional trusted ``PLAN`` commit SHA used to verify dependency bindings.
    frozen_inventory : dict[str, dict[str, dict[str, Any]]] or None, default=None
        Optional frozen test inventory used together with ``plan_sha`` to detect
        shadowing/rebinding (e.g. a nested ``conftest.py`` fixture override).

    Returns
    -------
    list[dict[str, Any]]
        Violation records with error codes ``plan.frozen_dependency_modified``
        or ``plan.frozen_dependency_rebound``.
    """

    def _read_at_head(rel_path: str) -> str | None:
        try:
            return show_file_at_rev(repo_root, head_sha, rel_path)
        except GitError:
            return None

    violations = check_frozen_dependencies(frozen_dependencies, _read_at_head)
    if plan_sha and frozen_inventory:

        def _read_at_plan(rel_path: str) -> str | None:
            try:
                return show_file_at_rev(repo_root, plan_sha, rel_path)
            except GitError:
                return None

        violations.extend(
            check_frozen_dependency_bindings(frozen_inventory, _read_at_plan, _read_at_head)
        )
    return violations


def _run_red_phase_check(
    repo_root: Path,
    *,
    base_sha: str,
    plan_sha: str,
    frozen_inventory: dict[str, dict[str, dict[str, Any]]],
    python_exe: Path,
    change_type: str,
    attestation_key_env: str | None = None,
) -> tuple[dict[str, str], list[dict[str, Any]], bool]:
    """Execute frozen tests on an isolated ``BASE`` export overlaid with ``PLAN`` tests.

    Returns ``(results_by_test_id, errors, is_tool_error)``.
    """
    with tempfile.TemporaryDirectory(prefix="custos-red-") as tmp_dir:
        sandbox = Path(tmp_dir) / "base"
        sandbox.mkdir()
        arch = subprocess.run(
            ["git", "archive", "--format=tar", base_sha],
            cwd=repo_root,
            capture_output=True,
            check=False,
        )
        if arch.returncode != 0:
            err_msg = arch.stderr.decode("utf-8", errors="replace").strip()
            return (
                {},
                [{"code": "plan.red_phase_error", "message": f"git archive failed: {err_msg}"}],
                True,
            )
        with tarfile.open(fileobj=io.BytesIO(arch.stdout), mode="r:") as tf:
            tf.extractall(sandbox, filter="data")

        # Overlay frozen test files and any conftest.py changed in BASE..PLAN.
        overlay_paths: set[str] = set(frozen_inventory.keys())
        for status, path, _old in list_changed_status(repo_root, base_sha, plan_sha):
            if status != "D" and Path(path).name == "conftest.py":
                overlay_paths.add(path)

        for rel_path in sorted(overlay_paths):
            try:
                content = show_file_at_rev(repo_root, plan_sha, rel_path)
            except GitError:
                continue
            dest = sandbox / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")

        junit_path = Path(tmp_dir) / "red_junit.xml"
        env = sanitized_subprocess_env(
            extra={"PYTHONDONTWRITEBYTECODE": "1"},
            key_env=attestation_key_env,
        )
        cmd = [
            str(python_exe),
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            f"--rootdir={sandbox}",
            f"--junitxml={junit_path}",
            *sorted(frozen_inventory.keys()),
        ]
        proc = subprocess.run(
            cmd,
            cwd=sandbox,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        detailed = parse_junit_instance_outcomes(junit_path) if junit_path.is_file() else []

    results: dict[str, str] = {}
    errors: list[dict[str, Any]] = []
    missing_api_hint = any(
        tok in combined for tok in ("ModuleNotFoundError", "ImportError", "AttributeError")
    )

    for rel_path, tests in sorted(frozen_inventory.items()):
        mod_path = rel_path.removesuffix(".py").replace("/", ".")
        for test_name in sorted(tests):
            tid = f"{rel_path}::{test_name}"
            if "." in test_name:
                cls_name, fn_name = test_name.split(".", 1)
                exact_cls = f"{mod_path}.{cls_name}"
            else:
                fn_name = test_name
                exact_cls = mod_path

            matched = [
                outcome
                for classname, base_name, _raw_name, outcome in detailed
                if classname == exact_cls and base_name == fn_name
            ]
            if not matched:
                state = "RED" if (change_type == "feature" and missing_api_hint) else "INVALID"
            elif any(o == "error" for o in matched):
                state = "INVALID"
            elif any(o == "skipped" for o in matched):
                state = "INCONCLUSIVE"
            elif any(o == "failed" for o in matched):
                state = "RED"
            else:
                state = "GREEN"

            results[tid] = state
            if state in ("INVALID", "INCONCLUSIVE"):
                errors.append(
                    {
                        "code": "plan.red_phase_invalid",
                        "test": tid,
                        "state": state,
                        "message": f"RED-phase check for {tid} classified as {state}.",
                    }
                )
            elif state == "GREEN" and change_type in ("bugfix", "feature"):
                errors.append(
                    {
                        "code": "plan.red_phase_not_red",
                        "test": tid,
                        "state": state,
                        "message": (
                            f"Frozen test {tid} already passes (GREEN) on BASE for "
                            f"change_type='{change_type}'."
                        ),
                    }
                )

    return results, errors, False


def run_plan(
    repo_root: Path,
    config: CustosConfig,
    *,
    change: str,
    base: str,
    head: str = "HEAD",
    profile: str = "pure",
    declared_tier: str | None = None,
    allow_empty_reason: str | None = None,
    freeze_instances: bool = False,
    freeze_dependencies: bool = False,
    verify_red: bool = False,
    change_type: str = "bugfix",
    runner_python: str | None = None,
    schema_version: int | None = None,
) -> CommandResult:
    """Freeze independent expectations and test AST inventory into ``acceptance.yaml``.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    change : str
        Active OpenSpec change directory name under ``openspec/changes/``.
    base : str
        Base Git revision prior to the change.
    head : str, default="HEAD"
        ``PLAN`` commit revision containing frozen tests.
    profile : str, default="pure"
        Acceptance profile template (built-in or project-local).
    declared_tier : str or None, default=None
        Optional explicitly declared risk tier (must be ``>= floor``).
    allow_empty_reason : str or None, default=None
        Optional explicit justification permitting an empty frozen test set at ``R2+``.
    freeze_instances : bool, default=False
        Whether to collect and freeze concrete parameterized ``pytest`` nodeids.
    freeze_dependencies : bool, default=False
        Whether to freeze AST hashes of fixtures and local helpers used by frozen tests.
    verify_red : bool, default=False
        Whether to run frozen tests against ``BASE`` to verify pre-implementation RED phase.
    change_type : str, default="bugfix"
        Change type policy for ``--verify-red`` (``"bugfix"``, ``"feature"``, or ``"refactor"``).
    runner_python : str or None, default=None
        Optional Python interpreter path for ``pytest`` collection or RED-phase runs.
    schema_version : int or None, default=None
        Optional explicit ``acceptance.yaml`` schema version (``1`` or ``2``).

    Returns
    -------
    CommandResult
        Structured plan summary with exit code ``0``, ``1`` (downgrade, empty
        frozen tests, or RED-phase violation), or ``2`` (dirty checkout / missing change).
    """
    try:
        require_clean_checkout(repo_root)
        base_sha = resolve_rev(repo_root, base)
        plan_sha = resolve_rev(repo_root, head)
        if not is_ancestor(repo_root, base_sha, plan_sha):
            return CommandResult(
                command="plan",
                status="fail",
                exit_code=EXIT_FAIL,
                data={"base_sha": base_sha, "plan_sha": plan_sha},
                errors=(
                    {
                        "code": "plan.invalid_ancestry",
                        "message": (
                            f"BASE ({base_sha[:8]}) is not an ancestor of PLAN ({plan_sha[:8]})."
                        ),
                    },
                ),
            )
        changed = list_changed_files(repo_root, base_sha, plan_sha)
    except GitError as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    change_dir = repo_root / "openspec" / "changes" / change
    if not change_dir.is_dir():
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={"change": change},
            errors=(
                {
                    "code": "openspec.change_missing",
                    "message": f"OpenSpec change directory not found: {change_dir}",
                },
            ),
        )

    try:
        template = load_profile(repo_root, profile, profiles_dir=config.profiles_dir)
    except ProfileError as exc:
        return CommandResult(
            command="plan",
            status="fail" if exc.is_policy_failure else "error",
            exit_code=EXIT_FAIL if exc.is_policy_failure else EXIT_ERROR,
            data={"profile": profile},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    profile_min_tier = template.get("minimum_tier")
    if (
        declared_tier is not None
        and isinstance(profile_min_tier, str)
        and tier_rank(declared_tier) < tier_rank(profile_min_tier)
    ):
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "profile": profile,
                "minimum_tier": profile_min_tier,
                "declared_tier": declared_tier,
            },
            errors=(
                {
                    "code": "profile.downgrade_forbidden",
                    "message": (
                        f"Declared tier {declared_tier} is below profile '{profile}' "
                        f"minimum_tier {profile_min_tier}."
                    ),
                },
            ),
        )

    effective_declared = declared_tier or str(template.get("default_tier", "R2"))
    try:
        effective, floor, _per_file = resolve_effective_tier(
            changed, config, declared=effective_declared
        )
    except RiskDowngradeError as exc:
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={"floor_tier": exc.floor, "declared_tier": exc.declared},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    try:
        frozen_inventory = collect_frozen_inventory(repo_root, config, base_sha, plan_sha)
    except (GitError, SyntaxError) as exc:
        return CommandResult(
            command="plan",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": "plan.freeze_failed", "message": str(exc)},),
        )

    frozen_count = sum(len(tests) for tests in frozen_inventory.values())
    trimmed_reason = allow_empty_reason.strip() if allow_empty_reason else ""
    if tier_rank(effective) >= _TIER_R2_RANK and frozen_count == 0 and not trimmed_reason:
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "change": change,
                "profile": profile,
                "base_sha": base_sha,
                "plan_sha": plan_sha,
                "floor_tier": floor,
                "effective_tier": effective,
                "frozen_test_count": 0,
            },
            errors=(
                {
                    "code": "plan.empty_frozen_tests",
                    "message": (
                        "R2+ plan requires at least one frozen test_* function between "
                        "BASE and PLAN (or an explicit --allow-empty-reason)."
                    ),
                },
            ),
        )

    should_freeze_instances = freeze_instances or config.freeze_instances
    frozen_instances: list[str] = []
    if should_freeze_instances:
        if config.runner != "pytest":
            return CommandResult(
                command="plan",
                status="error",
                exit_code=EXIT_ERROR,
                data={"change": change, "runner": config.runner},
                errors=(
                    {
                        "code": "plan.freeze_instances_unsupported",
                        "message": "--freeze-instances requires runner = 'pytest'.",
                    },
                ),
            )
        if frozen_inventory:
            py_exe = _resolve_plan_python(repo_root, config, runner_python)
            ok, collected, collect_out = collect_pytest_nodeids(
                repo_root,
                py_exe,
                paths=sorted(frozen_inventory),
                attestation_key_env=config.attestation_key_env,
            )
            if not ok:
                return CommandResult(
                    command="plan",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={"change": change},
                    errors=(
                        {
                            "code": "plan.collect_instances_failed",
                            "message": f"pytest --collect-only failed: {collect_out[-500:]}",
                        },
                    ),
                )
            frozen_instances = collected

    should_freeze_dependencies = freeze_dependencies or config.freeze_dependencies
    frozen_dependencies: dict[str, dict[str, dict[str, str]]] = {}
    if should_freeze_dependencies and frozen_inventory:

        def _read_at_plan(rel_path: str) -> str | None:
            try:
                return show_file_at_rev(repo_root, plan_sha, rel_path)
            except GitError:
                return None

        frozen_dependencies = collect_frozen_dependencies(frozen_inventory, _read_at_plan)

    red_phase_doc: dict[str, Any] | None = None
    if verify_red and frozen_inventory:
        py_exe = _resolve_plan_python(repo_root, config, runner_python)
        red_results, red_errors, is_red_tool_err = _run_red_phase_check(
            repo_root,
            base_sha=base_sha,
            plan_sha=plan_sha,
            frozen_inventory=frozen_inventory,
            python_exe=py_exe,
            change_type=change_type,
            attestation_key_env=config.attestation_key_env,
        )
        red_phase_doc = {"change_type": change_type, "results": red_results}
        if red_errors:
            return CommandResult(
                command="plan",
                status="error" if is_red_tool_err else "fail",
                exit_code=EXIT_ERROR if is_red_tool_err else EXIT_FAIL,
                data={
                    "change": change,
                    "base_sha": base_sha,
                    "plan_sha": plan_sha,
                    "red_phase": red_phase_doc,
                },
                errors=tuple(red_errors),
            )

    acceptance_path = change_dir / "acceptance.yaml"
    existing_doc: dict[str, Any] = {}
    if acceptance_path.is_file():
        try:
            loaded_existing = yaml.safe_load(acceptance_path.read_text(encoding="utf-8"))
            if isinstance(loaded_existing, dict):
                existing_doc = loaded_existing
        except (OSError, yaml.YAMLError):
            existing_doc = {}

    schema_v2 = 2
    resolved_schema = (
        schema_version
        if schema_version is not None
        else (
            schema_v2
            if should_freeze_instances
            or should_freeze_dependencies
            or verify_red
            or existing_doc.get("schema_version") == schema_v2
            or "requirements" in existing_doc
            or "dimensions" in existing_doc
            else int(template.get("schema_version", 1))
        )
    )

    acceptance_doc: dict[str, Any] = {
        "schema_version": resolved_schema,
        "change": change,
        "profile": profile,
        "risk_tier": effective,
        "base_sha": base_sha,
        "expectations_sha": plan_sha,
        "plan_sha": plan_sha,
        "checks": template.get("checks", []),
    }
    if template.get("obligations"):
        acceptance_doc["obligations"] = template["obligations"]
    if "dimensions" in existing_doc:
        acceptance_doc["dimensions"] = existing_doc["dimensions"]
    if "requirements" in existing_doc:
        acceptance_doc["requirements"] = existing_doc["requirements"]
    acceptance_doc["frozen_tests"] = frozen_inventory
    if should_freeze_instances:
        acceptance_doc["frozen_instances"] = frozen_instances
    if should_freeze_dependencies:
        acceptance_doc["frozen_dependencies"] = frozen_dependencies
    if red_phase_doc is not None:
        acceptance_doc["red_phase"] = red_phase_doc
    if trimmed_reason:
        acceptance_doc["allow_empty_reason"] = trimmed_reason

    trace_errors = validate_traceability(repo_root, acceptance_doc, change=change)
    if trace_errors:
        return CommandResult(
            command="plan",
            status="fail",
            exit_code=EXIT_FAIL,
            data={
                "change": change,
                "schema_version": resolved_schema,
                "base_sha": base_sha,
                "plan_sha": plan_sha,
            },
            errors=tuple(trace_errors),
        )

    acceptance_path.write_text(
        yaml.safe_dump(acceptance_doc, sort_keys=False),
        encoding="utf-8",
    )

    result_data: dict[str, Any] = {
        "change": change,
        "profile": profile,
        "schema_version": resolved_schema,
        "base_sha": base_sha,
        "plan_sha": plan_sha,
        "floor_tier": floor,
        "effective_tier": effective,
        "acceptance_path": str(acceptance_path),
        "frozen_test_count": frozen_count,
    }
    if should_freeze_instances:
        result_data["frozen_instance_count"] = len(frozen_instances)

    return CommandResult(
        command="plan",
        status="pass",
        exit_code=EXIT_OK,
        data=result_data,
    )
