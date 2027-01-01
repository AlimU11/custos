# evidence-and-mutations Specification

## Purpose

Provide non-importing AST evidence review of test and gate changes directly from Git objects and a strict 4-state semantic mutation oracle for invariant counterexamples.

## Requirements

### Requirement: Non-Importing AST Evidence Review
`custos evidence --base BASE` SHALL inspect modified and added test, fixture, and gate files between `BASE` and `HEAD` directly from Git objects without importing candidate Python modules, reporting test counts, assertion counts, assertion-body modifications, suppressions, and test doubles for both `pytest` and `unittest`.

#### Scenario: Semantic weakening of an assertion body is flagged
- **WHEN** an existing test replaces `assert x == 5` with `assert x >= 0` while keeping the same total assertion count
- **THEN** `custos evidence` SHALL exit with code `1` and report the modified assertion body for that test file

#### Scenario: Adding a new test file without touching prior evidence passes cleanly
- **WHEN** `BASE..HEAD` only adds new test files and modifies no previously tracked test or gate files
- **THEN** `custos evidence` SHALL exit with code `0` and list the new test counts under `new`

### Requirement: Four-State Semantic Mutation Oracle
`custos mutate` SHALL evaluate each configured invariant mutation against an independent expected healthy vector and an explicit fault counterexample vector, classifying outcomes strictly as `KILLED`, `SURVIVED`, `INVALID`, or `INCONCLUSIVE`, and exiting with code `0` only when every case is `KILLED`.

#### Scenario: Exact counterexample classifies as KILLED
- **WHEN** the baseline trace matches the expected vector and the mutated trace matches the declared fault vector
- **THEN** `custos mutate` SHALL record outcome `KILLED`

#### Scenario: Unexpected error or unchanged output does not pass
- **WHEN** a mutated trace still matches the baseline vector or raises an unexpected unrelated error
- **THEN** `custos mutate` SHALL classify the case as `SURVIVED` or `INCONCLUSIVE` and exit with a non-zero code
