# evidence-and-mutations Specification

## Purpose

Provide non-importing AST evidence review of test and gate changes directly from Git objects and a strict 4-state semantic mutation oracle for invariant counterexamples.

## Requirements

### Requirement: Non-Importing AST Evidence Review
`custos evidence --base BASE` SHALL inspect modified and added test, fixture, and gate files between `BASE` and `HEAD` from Git objects without importing Python modules, reporting test counts, assertion changes, suppressions, and test doubles. When `--plan PATH` references an `acceptance.yaml` `schema_version: 2` with `requirements`, it SHALL also report `affected_guarantees`.

#### Scenario: Semantic weakening of an assertion body is flagged
- **WHEN** an existing test replaces `assert x == 5` with `assert x >= 0` while keeping the same total assertion count
- **THEN** `custos evidence` SHALL exit with code `1` and report the modified assertion body for that test file

#### Scenario: Adding a new test file without touching prior evidence passes cleanly
- **WHEN** `BASE..HEAD` only adds new test files and modifies no previously tracked test or gate files
- **THEN** `custos evidence` SHALL exit with code `0` and list the new test counts under `new`

#### Scenario: Explicit legacy test retirement requires SHA-bound approval
- **WHEN** `BASE..HEAD` removes a legacy test file or function and `custos evidence` is invoked with `--retire-review` matching `base_sha`, `reviewed_sha`, `verdict == "pass"`, and the exact retired file or `path::test_name` target
- **THEN** `custos evidence` SHALL allow the approved retirement while continuing to reject any unapproved removals or stale SHAs

#### Scenario: Modifying a traced test reports affected guarantees
- **WHEN** `custos evidence --base BASE --plan acceptance.yaml` inspects a modified or retired test bound to a requirement scenario in `acceptance.yaml` `schema_version: 2`
- **THEN** `custos evidence` SHALL include the affected `{requirement, scenario, coords, nodeid}` entries under `data.affected_guarantees`

### Requirement: Four-State Semantic Mutation Oracle
`custos mutate` SHALL evaluate each configured invariant mutation against an independent expected healthy vector and an explicit fault counterexample vector, classifying outcomes strictly as `KILLED`, `SURVIVED`, `INVALID`, or `INCONCLUSIVE`, and exiting with code `0` only when every case is `KILLED`.

#### Scenario: Exact counterexample classifies as KILLED
- **WHEN** the baseline trace matches the expected vector and the mutated trace matches the declared fault vector
- **THEN** `custos mutate` SHALL record outcome `KILLED`

#### Scenario: Unexpected error or unchanged output does not pass
- **WHEN** a mutated trace still matches the baseline vector or raises an unexpected unrelated error
- **THEN** `custos mutate` SHALL classify the case as `SURVIVED` or `INCONCLUSIVE` and exit with a non-zero code

#### Scenario: Strict type equality and degenerate expectations
- **WHEN** a mutation case compares values of different types such as `True` and `1`, or declares `expected_healthy` strictly equal to `expected_fault`
- **THEN** `custos mutate` SHALL treat `True` and `1` as unequal and SHALL classify degenerate equal expectations as `INVALID`
