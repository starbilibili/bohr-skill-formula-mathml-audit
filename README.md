# Formula MathML audit · 1.0

From the package root, run `python3 -B examples/run_minimal_demo.py`.
Python 3.9+ suffices. No install or network call is required.
Run `python3 -B scripts/self_check.py --strict-github` for packaging and synthetic probes.
The link check is syntactic. Confirm anonymous repository access separately.

Install the folder as /skills/weekly-skill or use S below.
Keep input, work and output disjoint. Use a fresh work folder for each case.
Follow SKILL.md for the two JSON contracts and cited draft. These contain the reader's scientific judgments.

```bash
S="$PWD"
I=/input
W=/app/work
O=/app/output
stage() {
  local tool="$1"
  shift
  python3 -B "$S/scripts/$tool.py" --input "$I" --work "$W" --output "$O" "$@"
}
stage formula_corpus_inventory
stage inspect_formula_corpus --formulas
# Write formula_audit_plan.json in work
stage mathml_and_symbol_verifier
stage derivation_and_numerical_verifier --rollback-verify
# Write formula_audit_payload.json and draft.md in work
stage formula_reconciler
stage contract_compiler --append-missing-claims
stage consistency_auditor
python3 -B "$O/repro_formula_audit.py"
```

Exit 0 means the stage accepted the evidence, including honest partials. Exit 2 requires checking the diagnostic.
The first inventory writes an early result. Compilation publishes a provisional result. Only the auditor signs a final state.
The six deliverables are result.json (contract view), formula_audit_report.md (narrative),
formula_and_variable_matrix.csv (expressions and definitions), derivation_and_recalc_audit.csv (operations and values),
tool_trace.json (portable commands) and final_reply_brief.md (bounded response).
Retain formula_snapshot.json and repro_formula_audit.py together. Replay verifies the snapshot hash and recomputes substitutions.
Use the trace with the same Skill version, input and authored contracts. Re-run the auditor last.

## Scope

Presentation MathML supplies the structural record. Plain text, PDF and tabular inputs provide supporting evidence.
No OCR, chemical identity inference, visual equation transcription or automatic proof of algebraic equivalence is performed.
The reader checks that the calculation expression, definitions and assumptions implement the cited equation.
The engine checks dependency order, quotations, arithmetic and dimensions. It cannot infer missing premises.
Catalog-only, malformed and ambiguous objects require review. Keep unavailable material in the uncertainty record.
A missing snapshot supports reported facts only. Never infer individual predictions from a summary.
Exact formula counts refer to publisher nodes. The catalog is counted separately.
A complete audit may flag a discrepancy. This says nothing about whether the original study is reproducible.

## Reproducibility

Use --stdlib-only on each stage to disable optional readers and SymPy.
The standard PDF reader runs first. On incomplete extraction the default tries available fitz, pdftotext,
pypdf, pdfminer and pdfplumber. Encrypted support in the portable reader covers empty-password R2/R3 only.
Recovered PDF text may differ between engines. Compare hashes only on identical readable evidence.
Optional SymPy uses an independent arithmetic walk and records a diagnostic outside core data.
Decimal precision is 28. Trigonometry passes through platform floating point.
The fingerprint uses UTF-8 compact JSON, sorted keys and SHA-256 over the six core fields listed in the verifier.
The demo combines the two per-case hashes as a sorted JSON object keyed by A and B.

The contract reader supports local JSON pointers, object and array projection, type unions, enums and common bounds.
It is a subset of JSON Schema 2020-12. Review unrecognized constraints and textual specifications manually.
Edit config/*.yaml as JSON, keep the unit vectors in SI order and rerun the demo after changes.
The MIT license covers this package. The examples are original synthetic material. Inputs retain their original terms.
