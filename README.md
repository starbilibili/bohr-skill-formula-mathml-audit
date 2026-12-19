# Formula MathML audit · 1.0

From the package root, run `python3 -B examples/run_minimal_demo.py`.
Add `--keep-out /tmp/s25_demo` to keep both branches' inputs, work and outputs for inspection.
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
python3 -B "$S/scripts/skill_runner.py" bootstrap --work "$W" --input "$I" --output "$O"
python3 -B "$S/scripts/skill_runner.py" inventory --work "$W" --bootstrap
python3 -B "$S/scripts/skill_runner.py" plan --work "$W" --emit-skeleton
python3 -B "$S/scripts/skill_runner.py" inspect --work "$W" --formulas --max-chars 3200
# Author plan.json from plan_skeleton.json, then validate:
python3 -B "$S/scripts/skill_runner.py" plan --work "$W" --plan "$W/plan.json"
# Author payload.json and draft.md from payload_skeleton.json, then:
python3 -B "$S/scripts/skill_runner.py" run-auto --work "$W" --plan "$W/plan.json" --payload "$W/payload.json" --draft "$W/draft.md" --resume-from execute
python3 -B "$O/repro_formula_audit.py"
```

`run-auto` checkpoints every step in `$W/state.json`; after an interruption rerun it with
`--resume-from <step>` (bootstrap, inventory, plan, execute, reconcile, compile, audit).
Each step also runs standalone; the legacy per-stage scripts remain available.
Validation failures return all errors at once with JSON paths and `fix_hint` (exit 2).

Exit 0 means the stage accepted the evidence, including honest partials. Exit 2 requires checking the diagnostic.
Step 0 and the first inventory write an early partial result. Compilation publishes a provisional result. Only the auditor signs a final state.
The eight deliverables are result.json (contract view), formula_audit_report.md (narrative),
formula_and_variable_matrix.csv (expressions and definitions), derivation_and_recalc_audit.csv (operations and values),
tool_trace.json (portable commands), final_reply_brief.md (bounded response),
formula_snapshot.json and repro_formula_audit.py (replay pair).
Replay verifies the snapshot hash and recomputes substitutions.
Use the trace with the same Skill version, input and authored contracts. Re-run the auditor last.

## 3 步替换成自己的输入数据

1. 准备新的 `$I` 目录：`task.md`、`case.json`（含 output_contract）、出版商 XML/文本/表格证据；保持 `$I` `$W` `$O` 互不重叠。
2. 用新的 `$W` 依次运行 `bootstrap`、`inventory --bootstrap`、`plan --emit-skeleton`，再按骨架撰写 `plan.json`、`payload.json`、`draft.md`（科学判断由读者填写）。
3. 运行 `run-auto ... --resume-from execute`，核对 `$W/gate_report.json` 与 `$O/final_reply_brief.md`；换案时更换全新 `$W`，不要复用旧锁与快照。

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

The contract reader implements JSON Schema Draft 2020-12: unevaluatedProperties/Items, if/then/else,
patternProperties, dependentRequired/Schemas, propertyNames, prefixItems, contains, not, numeric bounds,
local and bare-# references with siblings, and boolean subschemas. Unknown keywords are reported as annotations.
**注意：config/*.yaml 使用 JSON 子集语法（按 JSON 解析，不支持 YAML 锚点/多行字符串等扩展）。**
Edit config/*.yaml as JSON, keep the unit vectors in SI order and rerun the demo after changes.
The MIT license covers this package. The examples are original synthetic material. Inputs retain their original terms.
