# Review sheet

1. State scope and cite each answer with [C1] style identifiers.
2. Identify expressions by source triple and display the nested TeX.
3. Distinguish literal, inferred, background and unavailable meanings.
4. Describe steps, assumptions, approximations and boundaries.
5. Compare recomputed and reported quantities including units.
6. Supply body anchors, quotes, conditions and any contradictions.
7. Record uncertainty, abstentions, missing objects and replay command.

Use the supplied category enum for claims. A claim requires an array of evidence_anchors. Include evidence_quote when quoting. The compiler adds the verified numeric snippet. Provide extra contract keys under contract_values or in a JSON object passed to --projection. Whole-value placeholders like "{{variable_table}}" preserve types.

## Review replacement

Save a JSON object under work and pass its path to --review-overlay.
The replacement is a whole row. Indices start at zero. The example below shows the shape only.

```json
{"replacements":[{"section":"variable_bindings","index":0,"evidence_anchor":"DOC:SRC:PAR","evidence_quote":"exact supporting phrase","replacement":{"formula_id":"FORM","source_id":"SRC","paragraph_id":"PAR","symbol":"x","definition_tier":"explicit_in_paper","definition":"phrase","evidence_anchor":"DOC:SRC:PAR","evidence_quote":"exact supporting phrase"}}]}
```

Review the superseded record and recompute with --rollback-verify. A reported ratio of 1.0 means repeat computation matched without changing the frozen inventory or plan.
Use a concise brief covering state, supported finding, largest unresolved issue and paths. Keep at most 400 estimated tokens. Delete complete lines to shorten it.
