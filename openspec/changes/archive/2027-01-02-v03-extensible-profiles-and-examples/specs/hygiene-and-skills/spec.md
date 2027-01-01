## ADDED Requirements

### Requirement: Pluggable Documentation Example Handlers
`custos hygiene --examples` SHALL support consumer-configured handlers under `[[tool.custos.hygiene.example_handlers]]` with `language`, `command`, `modes`, and `default_mode`. It SHALL parse Markdown fence attributes (`custos:mode=<mode>`), skip `fragment` blocks unless `fragment` is listed in `modes`, write each block to a temporary file, expand `{python}`, `{mode}`, `{example}`, `{source_file}`, and `{block_index}`, and fail with `hygiene.docs_example_failed` on non-zero exit.

#### Scenario: Custom YAML handler executes validate, compile, execute, expect_error, and skips fragment
- **WHEN** `[[tool.custos.hygiene.example_handlers]]` configures `language = "yaml"` with `modes = ["validate", "compile", "execute", "expect_error"]` and `default_mode = "validate"`, and a Markdown file contains blocks for all five modes including `custos:mode=fragment`
- **THEN** `custos hygiene --examples` SHALL invoke the handler for `validate`, `compile`, `execute`, and `expect_error` with matching `{mode}` values, skip `fragment`, and exit with code `0` when all invoked blocks return `0`

#### Scenario: Failing custom documentation example reports block details
- **WHEN** a configured handler exits non-zero for a fenced block in a configured documentation file
- **THEN** `custos hygiene --examples` SHALL exit with code `1` and emit `hygiene.docs_example_failed` identifying the file path, language, mode, and block index
