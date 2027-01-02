# Proposal: v05-strict-contract-schemas

## Why

Silent typos and unexpected keys in public `custos` contract documents (`acceptance.yaml`, custom profiles, `review.json`, stage receipts, and `dual-run` scenario files) can silently weaken verification guarantees or mask misconfiguration. Before reaching `1.0`, every public contract format needs strict, zero-dependency schema validation and an offline `custos validate` CLI command.

## What Changes

- Add `src/custos/_contracts/schemas.py` implementing strict, typed validation for all five public contract formats (`acceptance`, `profile`, `review`, `receipt`, `scenarios`) using only Python 3.12+ stdlib and `pyyaml`.
- Reject unknown keys (`schema.unknown_key`), invalid types (`schema.invalid_type`), missing required fields (`schema.missing_field`), and invalid enum values (`schema.invalid_value`).
- Add `custos validate <path> [--kind auto|acceptance|profile|review|receipt|scenarios]` CLI command returning exit code `0` on valid documents, `1` on schema violations, and `2` on missing or unparseable files.
- Wire strict schema checks into custom profile resolution and `dual-run --scenarios-file` loading so contract typos fail fast.
