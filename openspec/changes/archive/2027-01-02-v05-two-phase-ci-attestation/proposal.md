# Proposal: Two-Phase CI Attestation and Complete Subprocess Key Isolation (`v0.5.0` Wave 3)

## Motivation

Inline receipt signing requires placing `CUSTOS_ATTESTATION_KEY` in the same CI job that runs candidate tests. Even with subprocess environment stripping, separating untrusted candidate execution from trusted HMAC-SHA256 attestation into two distinct CI jobs provides a stronger security boundary. Additionally, independent qualification identified remaining subprocess paths (`plan --freeze-instances`, `plan --verify-red`, `dual-run`, `hygiene --wheel`/`--imports`) that did not strip custom `attestation_key_env` names.

## Scope

1. Add `custos attest <receipt> [--output PATH] [--base BASE] [--head HEAD] [--attestation-key-env VAR]` (`run_attest`) to validate and sign an unsigned receipt against a clean Git checkout in an isolated trusted environment, setting `provenance.trust_boundary = "isolated_attestation"` (and optional `actor`).
2. Record `provenance.trust_boundary = "inline"` on inline-signed receipts.
3. Surface a structured `trust_chain` summary (`plan_sha`, `head_sha`, `receipt_producers`, `trust_boundaries`, `reviewer_id`) in `custos accept` and `custos explain`.
4. Ensure every candidate/tool subprocess invocation across `planning.py`, `dual_run.py`, and `hygiene.py` strips both `CUSTOS_ATTESTATION_KEY` and any configured custom `attestation_key_env`, enforced by an AST invariant test.
