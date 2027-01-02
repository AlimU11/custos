# Tasks: v04-verifiable-receipts-and-executable-profiles

- [x] 1. Propose and validate OpenSpec delta specs (`openspec validate --strict`)
- [x] 2. Freeze independent positive and adversarial tests in `tests/test_verifiable_receipts_and_profiles.py` at `PLAN`
- [x] 3. Implement `list_commit_identities` in `src/custos/_git.py` and config options in `src/custos/config.py`
- [x] 4. Implement receipt provenance, HMAC-SHA256 signing/verification, and reviewer independence in `src/custos/_verification/receipts.py`
- [x] 5. Wire receipt writing and attestation flags across `execution.py`, `mutations.py`, `dual_run.py`, `hygiene.py`, `acceptance.py`, and `cli.py`
- [x] 6. Implement executable profile obligation enforcement in `src/custos/_verification/acceptance.py`
- [x] 7. Run full verification (`pytest`, `ruff`, `ty`, `custos doctor`, `custos hygiene`, `custos evidence`, `custos archive-check`) and open PR targeting `master`
