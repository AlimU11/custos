"""Four-state semantic mutation oracle for targeted invariant counterexamples."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml

from custos._git import GitError, require_clean_checkout, resolve_rev
from custos._result import EXIT_ERROR, EXIT_FAIL, EXIT_OK, CommandResult
from custos._verification.receipts import sanitized_subprocess_env, write_receipt_file

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from custos.config import CustosConfig

MutationOutcome = Literal["KILLED", "SURVIVED", "INVALID", "INCONCLUSIVE"]


@dataclass(frozen=True)
class MutationCase:
    """Definition of a single targeted semantic mutation counterexample.

    Attributes
    ----------
    name : str
        Unique identifier for the mutation case.
    expected_healthy : Any
        Independent expected output vector for the unmutated baseline.
    expected_fault : Any
        Explicit expected fault vector (or ``{"exception": "<TypeName>"}``)
        when the mutation is active.
    baseline_fn : Callable[[], Any]
        Zero-argument callable producing the baseline trace.
    mutated_fn : Callable[[], Any]
        Zero-argument callable producing the mutated trace.
    """

    name: str
    expected_healthy: Any
    expected_fault: Any
    baseline_fn: Callable[[], Any]
    mutated_fn: Callable[[], Any]


@dataclass(frozen=True)
class MutationCaseResult:
    """Classification result for one evaluated ``MutationCase``.

    Attributes
    ----------
    name : str
        Identifier of the evaluated mutation case.
    outcome : MutationOutcome
        Strict 4-state verdict: ``"KILLED"``, ``"SURVIVED"``, ``"INVALID"``,
        or ``"INCONCLUSIVE"``.
    reason : str
        Short machine- and human-readable explanation of the classification.
    baseline_actual : Any
        Observed baseline value or exception descriptor.
    mutated_actual : Any
        Observed mutated value or exception descriptor.
    """

    name: str
    outcome: MutationOutcome
    reason: str
    baseline_actual: Any = None
    mutated_actual: Any = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the mutation case result to a JSON-compatible dictionary.

        Returns
        -------
        dict[str, Any]
            Dictionary containing ``name``, ``outcome``, ``reason``,
            ``baseline_actual``, and ``mutated_actual``.
        """
        return {
            "name": self.name,
            "outcome": self.outcome,
            "reason": self.reason,
            "baseline_actual": self.baseline_actual,
            "mutated_actual": self.mutated_actual,
        }


def _matches_expected_exception(expected: Any, exc: BaseException) -> bool:
    """Return True if ``expected`` declares an exception spec matching ``exc``."""
    if not isinstance(expected, dict) or "exception" not in expected:
        return False
    expected_name = expected.get("exception")
    if type(exc).__name__ != expected_name:
        return False
    match_text = expected.get("match")
    return not (isinstance(match_text, str) and match_text not in str(exc))


def _strict_equal(left: Any, right: Any) -> bool:
    """Compare two values with strict recursive type equality (e.g. ``True != 1``)."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if len(left) != len(right):
            return False
        right_typed = {(type(k), k): v for k, v in right.items()}
        for k, v in left.items():
            typed_key = (type(k), k)
            if typed_key not in right_typed or not _strict_equal(v, right_typed[typed_key]):
                return False
        return True
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(
            _strict_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def evaluate_mutation_case(case: MutationCase) -> MutationCaseResult:
    """Evaluate a single semantic mutation case into one of four strict states.

    Parameters
    ----------
    case : MutationCase
        Mutation case containing expected healthy/fault vectors and callables.

    Returns
    -------
    MutationCaseResult
        Classification result with outcome ``KILLED``, ``SURVIVED``,
        ``INVALID``, or ``INCONCLUSIVE``.
    """
    if _strict_equal(case.expected_healthy, case.expected_fault):
        return MutationCaseResult(
            name=case.name,
            outcome="INVALID",
            reason="expected_healthy and expected_fault must differ.",
        )

    try:
        baseline_actual = case.baseline_fn()
    except Exception as exc:  # noqa: BLE001
        return MutationCaseResult(
            name=case.name,
            outcome="INVALID",
            reason=f"Baseline raised {type(exc).__name__}: {exc}",
            baseline_actual={"exception": type(exc).__name__, "message": str(exc)},
        )

    if not _strict_equal(baseline_actual, case.expected_healthy):
        return MutationCaseResult(
            name=case.name,
            outcome="INVALID",
            reason="Baseline output did not match expected_healthy vector.",
            baseline_actual=baseline_actual,
        )

    try:
        mutated_actual = case.mutated_fn()
    except Exception as exc:  # noqa: BLE001
        exc_payload = {"exception": type(exc).__name__, "message": str(exc)}
        if _matches_expected_exception(case.expected_fault, exc):
            return MutationCaseResult(
                name=case.name,
                outcome="KILLED",
                reason="Mutated execution raised the declared fault exception.",
                baseline_actual=baseline_actual,
                mutated_actual=exc_payload,
            )
        return MutationCaseResult(
            name=case.name,
            outcome="INCONCLUSIVE",
            reason=f"Mutated execution raised unexpected {type(exc).__name__}: {exc}",
            baseline_actual=baseline_actual,
            mutated_actual=exc_payload,
        )

    if _strict_equal(mutated_actual, case.expected_fault):
        return MutationCaseResult(
            name=case.name,
            outcome="KILLED",
            reason="Mutated output matched declared expected_fault vector.",
            baseline_actual=baseline_actual,
            mutated_actual=mutated_actual,
        )

    if _strict_equal(mutated_actual, baseline_actual):
        return MutationCaseResult(
            name=case.name,
            outcome="SURVIVED",
            reason="Mutated output remained identical to baseline.",
            baseline_actual=baseline_actual,
            mutated_actual=mutated_actual,
        )

    return MutationCaseResult(
        name=case.name,
        outcome="INCONCLUSIVE",
        reason="Mutated output diverged from baseline but did not match expected_fault.",
        baseline_actual=baseline_actual,
        mutated_actual=mutated_actual,
    )


def evaluate_suite(cases: Sequence[MutationCase]) -> tuple[list[MutationCaseResult], bool]:
    """Evaluate a sequence of mutation cases and report whether every case was killed.

    Parameters
    ----------
    cases : Sequence[MutationCase]
        Ordered mutation cases to evaluate.

    Returns
    -------
    tuple[list[MutationCaseResult], bool]
        A pair ``(results, all_killed)`` where ``all_killed`` is ``True`` only
        when at least one case ran and every case classified as ``KILLED``.
    """
    results = [evaluate_mutation_case(case) for case in cases]
    all_killed = bool(results) and all(res.outcome == "KILLED" for res in results)
    return results, all_killed


def _run_cmd_vector(
    repo_root: Path,
    cmd: Sequence[str],
    *,
    attestation_key_env: str | None = None,
) -> Any:
    """Execute a subprocess command and decode stdout as JSON (falling back to stripped text)."""
    proc = subprocess.run(
        list(cmd),
        cwd=repo_root,
        env=sanitized_subprocess_env(key_env=attestation_key_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"exit code {proc.returncode}")
    raw = proc.stdout.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def run_mutate(
    repo_root: Path,
    config: CustosConfig,
    *,
    suite: str | None = None,
    config_path: str | None = None,
    base: str | None = None,
    write_receipt: str | None = None,
    attestation_key_env: str | None = None,
) -> CommandResult:
    """Execute a YAML-configured semantic mutation suite on a clean Git checkout.

    Parameters
    ----------
    repo_root : Path
        Target Git repository directory.
    config : CustosConfig
        Loaded ``custos`` configuration.
    suite : str or None, default=None
        Optional suite name inside the YAML file; runs all suites when ``None``.
    config_path : str or None, default=None
        Optional path to the mutation suite YAML (defaults to ``custos.mutations.yaml``).
    base : str or None, default=None
        Optional base Git revision recorded as ``base_sha`` in the mutation receipt.
    write_receipt : str or None, default=None
        Optional file path where a SHA-bound JSON receipt will be written.
    attestation_key_env : str or None, default=None
        Optional environment variable name holding the HMAC-SHA256 signing key.

    Returns
    -------
    CommandResult
        Structured mutation results with exit code ``0`` when all cases are
        ``KILLED``, ``1`` if any case fails to be killed, or ``2`` on dirty
        checkout / invalid configuration.
    """
    key_env = attestation_key_env or config.attestation_key_env
    try:
        require_clean_checkout(repo_root)
        head_sha = resolve_rev(repo_root, "HEAD")
        base_sha = resolve_rev(repo_root, base) if base is not None else None
    except GitError as exc:
        return CommandResult(
            command="mutate",
            status="error",
            exit_code=EXIT_ERROR,
            data={},
            errors=({"code": exc.code, "message": str(exc)},),
        )

    yaml_path = Path(config_path) if config_path else (repo_root / "custos.mutations.yaml")
    if not yaml_path.is_absolute():
        yaml_path = repo_root / yaml_path
    if not yaml_path.is_file():
        return CommandResult(
            command="mutate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"config_path": str(yaml_path)},
            errors=(
                {
                    "code": "mutate.config_missing",
                    "message": f"Mutation suite config not found: {yaml_path}",
                },
            ),
        )

    try:
        raw_doc = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return CommandResult(
            command="mutate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"config_path": str(yaml_path)},
            errors=({"code": "mutate.config_invalid", "message": str(exc)},),
        )

    if not isinstance(raw_doc, dict) or not isinstance(raw_doc.get("suites"), dict):
        return CommandResult(
            command="mutate",
            status="error",
            exit_code=EXIT_ERROR,
            data={"config_path": str(yaml_path)},
            errors=(
                {
                    "code": "mutate.config_invalid",
                    "message": "Mutation config must contain a top-level 'suites' mapping.",
                },
            ),
        )

    suites_map: dict[str, Any] = raw_doc["suites"]
    selected_names = [suite] if suite is not None else sorted(suites_map.keys())
    cases: list[MutationCase] = []

    for sname in selected_names:
        if sname not in suites_map or not isinstance(suites_map[sname], list):
            return CommandResult(
                command="mutate",
                status="error",
                exit_code=EXIT_ERROR,
                data={"suite": sname},
                errors=(
                    {"code": "mutate.suite_missing", "message": f"Unknown mutation suite: {sname}"},
                ),
            )
        for entry in suites_map[sname]:
            if not isinstance(entry, dict) or not all(
                k in entry
                for k in (
                    "name",
                    "expected_healthy",
                    "expected_fault",
                    "baseline_cmd",
                    "mutated_cmd",
                )
            ):
                return CommandResult(
                    command="mutate",
                    status="error",
                    exit_code=EXIT_ERROR,
                    data={"suite": sname},
                    errors=(
                        {
                            "code": "mutate.case_invalid",
                            "message": f"Invalid mutation case entry in suite '{sname}'.",
                        },
                    ),
                )
            b_cmd = [str(part) for part in entry["baseline_cmd"]]
            m_cmd = [str(part) for part in entry["mutated_cmd"]]
            cases.append(
                MutationCase(
                    name=str(entry["name"]),
                    expected_healthy=entry["expected_healthy"],
                    expected_fault=entry["expected_fault"],
                    baseline_fn=lambda c=b_cmd: _run_cmd_vector(
                        repo_root, c, attestation_key_env=key_env
                    ),
                    mutated_fn=lambda c=m_cmd: _run_cmd_vector(
                        repo_root, c, attestation_key_env=key_env
                    ),
                )
            )

    results, all_killed = evaluate_suite(cases)
    counts = {
        state: sum(1 for r in results if r.outcome == state)
        for state in ("KILLED", "SURVIVED", "INVALID", "INCONCLUSIVE")
    }
    data: dict[str, Any] = {
        "head_sha": head_sha,
        "suites": selected_names,
        "counts": counts,
        "results": [r.to_dict() for r in results],
    }
    if base_sha is not None:
        data["base_sha"] = base_sha

    if all_killed:
        result = CommandResult(command="mutate", status="pass", exit_code=EXIT_OK, data=data)
    else:
        errors = tuple(
            {
                "code": f"mutate.{r.outcome.lower()}",
                "message": f"Mutation case '{r.name}' classified as {r.outcome}: {r.reason}",
            }
            for r in results
            if r.outcome != "KILLED"
        )
        result = CommandResult(
            command="mutate",
            status="fail",
            exit_code=EXIT_FAIL,
            data=data,
            errors=errors
            or ({"code": "mutate.empty_suite", "message": "No mutation cases were executed."},),
        )

    if write_receipt is not None:
        receipt_payload: dict[str, Any] = {
            "schema_version": 1,
            "kind": "mutate",
            "head_sha": head_sha,
            "suites": selected_names,
            "counts": counts,
            "status": result.status,
            "exit_code": result.exit_code,
        }
        if base_sha is not None:
            receipt_payload["base_sha"] = base_sha
        write_receipt_file(write_receipt, receipt_payload, key_env=key_env)
    return result
