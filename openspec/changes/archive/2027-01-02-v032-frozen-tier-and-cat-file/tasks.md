## 1. Freeze Independent Tests (PLAN Commit)
- [x] 1.1 Write independent tests in `tests/test_v032_frozen_tier.py` covering Q08 (CLI `--tier` downgrade, working-tree `acceptance.yaml` R2→R1 downgrade, escalation, lower-tier verify receipt) and Q09 (`git cat-file -p`)
- [x] 1.2 Verify new tests fail against `v0.3.1` and commit OpenSpec + frozen tests as `PLAN`

## 2. Implementation (Q08 & Q09)
- [x] 2.1 Resolve Git-trusted `PLAN` `risk_tier` before computing `effective_tier` in `src/custos/_verification/execution.py` and `src/custos/_verification/acceptance.py`, emitting `risk.frozen_tier_downgrade` and `accept.receipt_tier_insufficient`
- [x] 2.2 Switch `show_file_at_rev` in `src/custos/_git.py` to `git cat-file -p`

## 3. Verification & Release Prep
- [x] 3.1 Run `ruff check .`, `ty check --error-on-warning`, `pytest`, `openspec validate --strict`, and `custos` dogfooding
- [x] 3.2 Archive change, bump version to `0.3.2`, sync skills, and open PR
