"""Risk-gated OpenSpec verification engine public facade.

Re-exports the verification lifecycle commands from ``custos._verification``
while maintaining a stable public import surface.
"""

from __future__ import annotations

from custos._contracts.schemas import run_validate
from custos._verification.acceptance import run_accept
from custos._verification.archive import run_archive_check
from custos._verification.dual_run import run_dual_run
from custos._verification.execution import run_verify
from custos._verification.explain import format_explain_text, run_explain, run_init
from custos._verification.planning import run_plan
from custos._verification.provenance import run_doctor, run_tier
from custos._verification.receipts import run_attest

__all__ = [
    "format_explain_text",
    "run_accept",
    "run_archive_check",
    "run_attest",
    "run_doctor",
    "run_dual_run",
    "run_explain",
    "run_init",
    "run_plan",
    "run_tier",
    "run_validate",
    "run_verify",
]
