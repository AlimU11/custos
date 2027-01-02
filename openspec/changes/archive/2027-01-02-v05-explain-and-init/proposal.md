# Proposal: v05-explain-and-init

## Why

As `custos` enforces richer acceptance obligations (frozen tests, frozen dependency hashes and bindings, applicability matrices, custom profile obligations, reviewer independence, and HMAC-SHA256 attestation), developers and CI operators need a single diagnostic command that explains *why* acceptance is blocked and what concrete actions unblock it. In addition, adopting `custos` in a new repository currently requires hand-writing `[tool.custos]` tables in `pyproject.toml`.

## What Changes

- Add `custos explain` (JSON by default, `--format text` for structured human-readable output) wrapping the Git-trusted `accept` evaluation with categorized status sections (`risk`, `frozen_plan`, `obligations`, `review`, `attestation`) and actionable `next_actions`.
- Add `custos init` to idempotently scaffold `[tool.custos]` configuration in `pyproject.toml`, optionally creating OpenSpec directories (`--openspec`) and syncing bundled role skills (`--sync-skills`).
