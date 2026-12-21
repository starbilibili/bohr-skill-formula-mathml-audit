"""Single-entry Card A state machine wrapping the S25 formula audit domain scripts."""

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import common
from common import *
from mathml_and_symbol_verifier import verify, index_evidence, locks, triple
from formula_reconciler import reconcile
from derivation_and_numerical_verifier import core_hash
from harness_core.skill_runner import PipelineAdapter, StateManager, STEPS, normalize_step_name
from harness_core import bounded_io
from harness_core.bootstrap_skeleton import bootstrap_outputs, has_placeholder_guard

PLAN_FILE = "formula_audit_plan.json"
PAYLOAD_FILE = "formula_audit_payload.json"
ADAPTER = PipelineAdapter(
    name="formula-mathml-parsing-and-audit",
    skill_dir=ROOT,
    entry_script="scripts/skill_runner.py",
)
ENTRY = 'python3 -B "$S/scripts/skill_runner.py"'


def next_cmd(step, extra=""):
    return f'{ENTRY} {step} --work "$W"' + extra


def trunc(s):
    return bounded_io.truncate_text_bounded(s, max_chars=3200)


def diag_write(w, stage, status, blocking, uncomputed, nxt):
    write(
        w / "partial_diagnostics.json",
        dict(
            status=status,
            stage=stage,
            blocking_issues=list(blocking)[:20],
            uncomputed_required_fields=list(uncomputed),
            next_cmd=nxt,
        ),
    )


def fail(acc, w, mgr, step, nxt, write_diag=True):
    write(w / (step + "_errors.json"), acc.to_dict())
    if write_diag:
        diag_write(w, step, "partial", acc.blocking_issues(20), [], nxt)
    if mgr.exists():
        mgr.record_step_fail(step, acc, next_cmd=nxt)
    print(acc.to_bounded_text(3200))
    return 2


def run_stage(script, i, w, o, *flags):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            str(HERE / (script + ".py")),
            "--input",
            str(i),
            "--work",
            str(w),
            "--output",
            str(o),
            *map(str, flags),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )


def stage_error(acc, proc, code, hint):
    acc.add(code, (proc.stderr.strip() or proc.stdout.strip() or "stage failed")[:400], fix_hint=hint)


def required_fields(schema):
    return sorted(
        {
            k
            for group in schema_choices(schema, schema)
            for s in group
            for k in as_list(s.get("required"))
        }
    )


def ensure_state(mgr, w, i, o, case_id=None):
    return mgr.init_or_load(skill_dir=ROOT, input_dir=i, output_dir=o, case_id=case_id)


def cmd_bootstrap(args, ctx):
    w, i, o, mgr = ctx
    case = {}
    if (i / "case.json").is_file():
        try:
            case = as_dict(load(i / "case.json"))
        except ValueError:
            case = {}
    ensure_state(mgr, w, i, o, case.get("case_id"))
    schema, _ = contract(case)
    stub = dict(case_id=case.get("case_id"), assets=[], tables=[])
    res = bootstrap_outputs(
        w, o, stub, schema, current_step="bootstrap", next_cmd=next_cmd("inventory", " --bootstrap")
    )
    mgr.record_step_ok(
        "bootstrap",
        artifacts={"state": "state.json", "result": "result.json"},
        next_cmd=next_cmd("inventory", " --bootstrap"),
    )
    print(trunc(dump(dict(step="bootstrap", **res, next_cmd=next_cmd("inventory", " --bootstrap")))))
    return 0


def cmd_inventory(args, ctx):
    w, i, o, mgr = ctx
    if getattr(args, "bootstrap", False) or not (o / "result.json").exists():
        rc = cmd_bootstrap(args, ctx)
        if rc:
            return rc
    flags = ["--stdlib-only"] if getattr(args, "stdlib_only", False) else []
    proc = run_stage("formula_corpus_inventory", i, w, o, *flags)
    if proc.returncode:
        acc = ErrorAccumulator("inventory")
        stage_error(acc, proc, "INVENTORY_BLOCKED", "Check input readability and case.json, then rerun inventory.")
        return fail(acc, w, mgr, "inventory", next_cmd("inventory", " --bootstrap"))
    inv = load(w / "formula_inventory.json")
    write(
        w / "data_inventory.json",
        dict(
            case_id=inv["case_id"],
            missing_branch_detected=inv["missing_branch_detected"],
            counts={k: len(inv[k]) for k in ("assets", "formulas", "tables", "metrics", "paragraph_chunks")},
            assets=[{k: v for k, v in a.items() if k != "records"} for a in inv["assets"]],
            tables=[{k: t[k] for k in ("doc_id", "table_id", "name", "row_count")} for t in inv["tables"]],
            workflows=inv["workflows"],
        ),
    )
    write(w / "rule_chunks.json", inv["paragraph_chunks"])
    schema, _ = contract(inv["case"])
    have = load(o / "result.json") if (o / "result.json").exists() else {}
    acc = ErrorAccumulator("inventory")
    validate_against_contract(have, schema, accumulator=acc)
    if acc.error_count:
        return fail(acc, w, mgr, "inventory", next_cmd("inventory", " --bootstrap"))
    nxt = next_cmd("plan", " --emit-skeleton")
    diag_write(
        w,
        "inventoried",
        "partial",
        [],
        [k for k in required_fields(schema) if k not in have],
        nxt,
    )
    mgr.record_step_ok("inventory", artifacts={"formula_inventory": "formula_inventory.json"}, next_cmd=nxt)
    summary = {k: len(inv[k]) for k in ("assets", "formulas", "tables", "metrics", "paragraph_chunks")}
    summary["missing_branch_detected"] = inv["missing_branch_detected"]
    print(trunc(dump(dict(step="inventory", **summary, next_cmd=nxt))))
    return 0


_FUNC_WORDS = frozenset({"ln", "log", "log10", "exp", "sqrt", "sin", "cos", "tan", "min", "max", "abs", "lim", "sum", "prod", "int", "det", "dim"})


def extract_symbols(ast, latex=""):
    found = []

    def add(tok):
        tok = (tok or "").strip()
        if not tok or tok.lower() in _FUNC_WORDS:
            return
        if tok not in found:
            found.append(tok)

    def flat_text(node):
        if not isinstance(node, dict):
            return ""
        parts = [node.get("text") or ""]
        for c in node.get("children") or []:
            parts.append(flat_text(c))
            parts.append(c.get("tail") or "")
        return "".join(parts).strip()

    def walk(node):
        if not isinstance(node, dict):
            return
        tag = str(node.get("tag", "")).lower()
        ch = node.get("children") or []
        if tag in ("msub", "msup", "msubsup") and len(ch) >= 2:
            base_t = flat_text(ch[0])
            sub_t = flat_text(ch[1])
            if re.fullmatch(r"[A-Za-zα-ωΑ-Ω][A-Za-z0-9_]{0,11}", base_t) and re.fullmatch(r"[A-Za-z0-9,]{1,10}", sub_t):
                sep = "_" if tag != "msup" else "^"
                add(f"{base_t}{sep}{sub_t}")
                add(base_t)
                return
        if tag == "mi":
            t = (node.get("text") or "").strip()
            if re.fullmatch(r"[A-Za-zα-ωΑ-Ω][A-Za-z0-9_]{0,15}", t):
                add(t)
        for c in ch:
            walk(c)

    if isinstance(ast, dict) and ast.get("tag") != "latex":
        walk(ast)
    if not found and latex:
        cleaned = re.sub(r"\\(?:frac|dfrac|tfrac|sqrt|text|mathrm|mathbf|left|right|begin|end|cdot|times|aligned|cases|pmatrix|bmatrix|vec|hat|bar|overline|tilde|overrightarrow)\b", " ", latex)
        for m in re.findall(r"\\[A-Za-z]+|[A-Za-zα-ωΑ-Ω][A-Za-z0-9_]{0,11}", cleaned):
            add(m)
    return found[:12]


def first_symbol(ast, latex=""):
    syms = extract_symbols(ast, latex)
    return syms[0] if syms else ""


def emit_skeletons(w, inv):
    case = inv["case"]
    missing = inv["missing_branch_detected"]
    pub = [f for f in inv["formulas"] if not f.get("catalog") and f.get("latex")]
    triples = [{k: f[k] for k in ("doc_id", "source_id", "paragraph_id", "formula_id")} for f in pub]
    chunks = {c["anchor"]: c for c in inv["paragraph_chunks"]}

    def anchor_for(f):
        a = f["doc_id"] + ":" + f["source_id"] + ":" + f["paragraph_id"]
        if a in chunks:
            return a
        return next((c["anchor"] for c in inv["paragraph_chunks"] if c["doc_id"] == f["doc_id"]), "")

    bindings = []
    if not missing:
        for f in pub:
            sym = first_symbol(f.get("ast"), f.get("latex", ""))
            if not sym:
                continue
            row = dict(
                doc_id=f["doc_id"],
                source_id=f["source_id"],
                paragraph_id=f["paragraph_id"],
                formula_id=f["formula_id"],
                symbol=sym,
                definition_tier="unreported",
            )
            a = anchor_for(f)
            if a:
                row.update(evidence_anchor=a, evidence_quote=chunks[a]["text"][:600])
            bindings.append(row)
    plan_skel = dict(
        case_topic=as_str(case.get("question")) or (str(inv["case_id"]) + " formula audit"),
        source_mode="publisher" if pub and not missing else "reported_snapshot",
        target_formulas=[] if missing else triples,
        variable_bindings=bindings,
        derivation_steps=[],
        substitution_cases=[],
        missing_branch_declarations=[
            dict(branch=b, missing_objects=["formula", "individual_predictions", "raw_inputs"])
            for b in ("derivation", "recalculation")
        ]
        if missing
        else [],
        reported_metrics=[
            dict(evidence_anchor=r["anchor"], evidence_quote=r["text"])
            for r in inv["metrics"]
            if len(r["text"]) <= 1500
        ][:12]
        if missing
        else [],
        integrity_locks=dict(anti_zero_fill_lock=True, anti_backderivation_lock=True),
    )
    first_anchor = (anchor_for(pub[0]) if pub else "") or next(
        (r["anchor"] for r in inv["metrics"]), next(iter(chunks), "")
    )
    responses = []
    for wf in inv["workflows"]:
        base = dict(wf) if isinstance(wf, dict) else dict(workflow=str(wf))
        base["response"] = "Answer this workflow question with cited evidence from the inventory."
        responses.append(base)
    payload_skel = dict(
        workflow_responses=responses,
        claims=[
            dict(
                claim_id="C1",
                category="missing_branch_and_abstention" if missing else "numerical_and_dimensional_verification",
                text="State one verified finding with its reported numbers and explicit scope.",
                evidence_anchors=[first_anchor] if first_anchor else [],
            )
        ],
        uncertainty=["Evidence is limited to the supplied documents and stated assumptions."],
        limitations=["No OCR, live literature search or automatic algebraic proof is performed."],
        contract_values={},
    )
    payload_schema = load(ROOT / "schemas/formula_audit_payload.schema.json")
    plan_schema = load(ROOT / "schemas/formula_audit_plan.schema.json")
    non_bridge_chunks = [c for c in inv["paragraph_chunks"] if "~" not in c.get("paragraph_id", "")]
    seen_anchors = set()
    formula_details = []
    for f in pub[:20]:
        a = anchor_for(f)
        seen_anchors.add(a)
        formula_details.append(
            dict(
                formula_id=f["formula_id"],
                doc_id=f["doc_id"],
                source_id=f["source_id"],
                paragraph_id=f["paragraph_id"],
                anchor=a,
                latex=f.get("latex", ""),
                tex_comparison=f.get("tex_comparison", ""),
                symbols=extract_symbols(f.get("ast"), f.get("latex", "")),
                text=(chunks[a]["text"][:700] if a in chunks else ""),
            )
        )
    extra_anchors = [
        dict(anchor=c["anchor"], quote=c["text"][:280])
        for c in (non_bridge_chunks or inv["paragraph_chunks"])
        if c["anchor"] not in seen_anchors
    ][:10]
    tables_summary = [
        dict(
            table_id=t["table_id"],
            name=t["name"],
            columns=list(t["rows"][0]) if t.get("rows") else [],
            rows=t["rows"][1:12],
        )
        for t in inv["tables"][:6]
    ]
    first_f = pub[0] if pub else {}
    hints = dict(
        case_id=inv["case_id"],
        missing_branch_detected=missing,
        formula_details=formula_details,
        tables_summary=tables_summary,
        extra_anchors=extra_anchors,
        units=sorted(RULES["unit_dimensions_and_conversions"]),
        definition_tiers=RULES["variable_definition_tiers"],
        claim_categories=payload_schema["properties"]["claims"]["items"]["properties"]["category"]["enum"],
        extra_contract_fields=[k for k in required_fields(contract(case)[0]) if k not in {"case_id","status","summary","sources","parsed_formulas","variable_table","derivation_chains","numerical_checks","missing_branch_audit","conservation_summary","claims","workflow_responses","uncertainty","limitations","change_records","core_sha256","advisory_issues","blocking_issues","verified_reported_metrics_and_conditions","abstained_branches","missing_branch_detected","anti_zero_fill_lock","anti_backderivation_lock","catalog_links","review_changes"}],
        rules=dict(
            explicit="definition & symbol & non-unreported unit/range must appear in evidence_quote; variable_bindings[].paragraph_id MUST match evidence_anchor paragraph_id (the definition paragraph, even if different from the formula paragraph)",
            inferred="needs basis + anchor + quote",
            substitution="expression uses + - * / ** sqrt ln log log10 exp abs min max; omit computed_value",
            derivation="step_id, from_formula_ids, to_formula_id, depends_on, operation, assumptions, approximations, boundary_conditions, evidence_anchor, evidence_quote",
            payload="Leave contract_values={} unless extra_contract_fields is non-empty! Never put change_records, summary, status, sources, or parsed_formulas inside contract_values.",
            draft="every non-heading line cites [C1]; numbers/counts match verified snapshot or quote",
        ),
        examples=dict(
            binding=dict(
                doc_id=first_f.get("doc_id", "D001"),
                source_id=first_f.get("source_id", "paper"),
                paragraph_id=first_f.get("paragraph_id", "par1"),
                formula_id=first_f.get("formula_id", "EQ_01"),
                symbol=first_symbol(first_f.get("ast"), first_f.get("latex", "")) or "x",
                definition_tier="explicit_in_paper",
                definition="literal substring",
                unit="J/mol",
                range="positive",
                evidence_anchor=first_anchor,
                evidence_quote="literal substring",
            ),
            step=dict(
                step_id="S01",
                from_formula_ids=[first_f.get("formula_id", "EQ_01")],
                to_formula_id="EQ_02",
                depends_on=[],
                operation="Rearrange algebraically.",
                assumptions=["constant temperature"],
                approximations=[],
                boundary_conditions=["m > 0"],
                evidence_anchor=first_anchor,
                evidence_quote="literal substring",
            ),
            sub=dict(
                case_id="run1",
                formula_id=first_f.get("formula_id", "EQ_01"),
                expression="H / m",
                inputs={"H": {"value": 9, "unit": "kJ/mol"}, "m": {"value": 3, "unit": "1"}},
                reported_value=3000,
                reported_unit="J/mol",
                evidence_anchor=first_anchor,
                evidence_quote="literal substring",
            ),
            claim=dict(
                claim_id="C1",
                category="numerical_and_dimensional_verification",
                text="Verified finding with explicit scope.",
                evidence_anchors=[first_anchor] if first_anchor else [],
            ),
        ),
    )
    for obj in (plan_skel, payload_skel, hints):
        hits = has_placeholder_guard(obj)
        require(not hits, "skeleton placeholder token " + str(hits[:3]))
    bounded_io.write_json(w / "plan_skeleton.json", plan_skel)
    bounded_io.write_json(w / "payload_skeleton.json", payload_skel)
    bounded_io.write_json(w / "skeleton_hints.json", hints)
    if missing or not pub:
        body = ["- [C1] Publisher formulas are absent; only reported metrics and conditions are verified."]
    else:
        body = [
            f"- [C1] {f['formula_id']} keeps its MathML hierarchy at {f['doc_id']}:{f['source_id']}:{f['paragraph_id']}."
            for f in pub[:4]
        ]
    scaffold = "\n".join(
        [
            "# Formula audit draft",
            "",
            "## 1 Structure and provenance",
            *body,
            "",
            "## 2 Numerical conclusions",
            "- [C1] Fill computed versus reported values from verified_formula_snippet.md after execute.",
            "",
            "## 3 Limits",
            "- [C1] Evidence is limited to the supplied documents; unavailable branches stay insufficient_evidence.",
            "",
        ]
    )
    require(not has_placeholder_guard(scaffold), "scaffold placeholder token")
    write(w / "draft_scaffold.md", scaffold)
    if not (w / "draft.md").exists():
        write(w / "draft.md", scaffold)
    return dict(
        skeleton_written=True,
        target_formulas=len(plan_skel["target_formulas"]),
        files=["plan_skeleton.json", "payload_skeleton.json", "skeleton_hints.json", "draft_scaffold.md"],
    )


def validate_plan(path, w, mgr):
    acc = ErrorAccumulator("plan")
    try:
        plan = load(path)
    except (ValueError, OSError) as exc:
        acc.add("PLAN_UNREADABLE", str(exc)[:300], path=str(path), fix_hint="Write valid JSON at the --plan path.")
        return fail(acc, w, mgr, "plan", next_cmd("plan", ' --plan "$W/plan.json"'))
    schema = load(ROOT / "schemas/formula_audit_plan.schema.json")
    validate_against_contract(plan, schema, accumulator=acc)
    inv = load(w / "formula_inventory.json")
    if isinstance(plan, dict):
        pub = {
            triple(f)
            for f in inv["formulas"]
            if not f.get("catalog") and f.get("latex")
        }
        for idx, x in enumerate(as_list(plan.get("target_formulas"))):
            if isinstance(x, dict) and all(k in x for k in ("source_id", "paragraph_id", "formula_id")):
                acc.check(
                    triple(x) in pub,
                    "PLAN_TARGET",
                    f"unknown source triple {triple(x)}",
                    path=f"$.target_formulas[{idx}]",
                    fix_hint="Copy exact triples from plan_skeleton.json target_formulas (inventory formulas).",
                )
        ev = index_evidence(inv)
        for idx, x in enumerate(as_list(plan.get("variable_bindings"))):
            if isinstance(x, dict) and x.get("evidence_anchor"):
                acc.check(
                    x["evidence_anchor"] in ev,
                    "PLAN_ANCHOR",
                    f"unknown evidence_anchor {x['evidence_anchor']}",
                    path=f"$.variable_bindings[{idx}].evidence_anchor",
                    fix_hint="Use an anchor from skeleton_hints.json evidence_anchors.",
                )
    v = None
    if not acc.has_errors:
        try:
            v = verify(plan, inv)
        except ValueError as exc:
            acc.add("PLAN_DOMAIN", str(exc)[:300], path="$.plan", fix_hint="Fix the flagged plan field; see schemas/formula_audit_plan.schema.json and resources guides.")
    if acc.has_errors:
        return fail(acc, w, mgr, "plan", next_cmd("plan", ' --plan "$W/plan.json"'))
    write(w / PLAN_FILE, plan)
    lock = dict(plan=plan, verified=v, inventory_sha256=digest(inv))
    write(w / "formula_plan_lock.json", lock)
    write(w / "verified_formulas_and_vars.json", v)
    TraceLogger(w).log(lock=digest(lock))
    mgr.record_step_ok("plan", artifacts={"plan_lock": "formula_plan_lock.json"}, next_cmd=next_cmd("execute"))
    print(
        trunc(
            dump(
                dict(
                    step="plan",
                    formulas=len(v["parsed_formulas"]),
                    variables=len(v["variable_table"]),
                    issues=v["blocking_issues"][:4],
                    next_cmd=next_cmd("execute"),
                )
            )
        )
    )
    return 0


def cmd_plan(args, ctx):
    w, i, o, mgr = ctx
    ensure_state(mgr, w, i, o)
    if getattr(args, "emit_skeleton", False):
        inv = load(w / "formula_inventory.json")
        res = emit_skeletons(w, inv)
        st = mgr.load()
        st["current_step"] = "plan"
        st["resume_from_hint"] = "plan"
        st["next_cmd"] = next_cmd("plan", ' --plan "$W/plan.json"')
        mgr.save(st)
        print(trunc(dump(dict(step="plan", **res, next_cmd=st["next_cmd"]))))
        return 0
    path = Path(args.plan) if getattr(args, "plan", None) else w / PLAN_FILE
    return validate_plan(path, w, mgr)


def cmd_execute(args, ctx):
    w, i, o, mgr = ctx
    if getattr(args, "rollback_to", None):
        mgr.rollback_to(normalize_step_name(args.rollback_to))
    resume = getattr(args, "resume_from", None)
    if resume:
        step = normalize_step_name(resume)
        if STEPS.index(step) > STEPS.index("execute"):
            print(trunc(dump(dict(step="execute", skipped=True, resume_from=step, next_cmd=next_cmd(step)))))
            return 0
    if getattr(args, "plan", None):
        rc = validate_plan(Path(args.plan), w, mgr)
        if rc:
            return rc
    flags = ["--rollback-verify"]
    if getattr(args, "review_overlay", None):
        flags += ["--review-overlay", str(args.review_overlay)]
    if getattr(args, "stdlib_only", False):
        flags.append("--stdlib-only")
    proc = run_stage("derivation_and_numerical_verifier", i, w, o, *flags)
    if proc.returncode:
        acc = ErrorAccumulator("execute")
        stage_error(acc, proc, "EXECUTE_BLOCKED", "Fix the flagged plan/overlay field, then rerun execute.")
        return fail(acc, w, mgr, "execute", next_cmd("execute"))
    diag_write(w, "executed", "partial", [], [], next_cmd("reconcile"))
    mgr.record_step_ok("execute", artifacts={"snapshot": "formula_snapshot.json"}, next_cmd=next_cmd("reconcile"))
    print(trunc(proc.stdout.strip() or dump(dict(step="execute", ok=True))))
    return 0


def cmd_reconcile(args, ctx):
    w, i, o, mgr = ctx
    if getattr(args, "scaffold_draft", False):
        inv = load(w / "formula_inventory.json")
        emit_skeletons(w, inv)
        print(trunc(dump(dict(step="reconcile", scaffold_written=True))))
        return 0
    if getattr(args, "payload", None):
        src = Path(args.payload)
        if src.absolute() != (w / PAYLOAD_FILE).absolute():
            write(w / PAYLOAD_FILE, load(src))
    if getattr(args, "draft", None):
        src = Path(args.draft)
        if src.absolute() != (w / "draft.md").absolute():
            write(w / "draft.md", src.read_text("utf8"))
    acc = ErrorAccumulator("reconcile")
    try:
        r = reconcile(w, acc)
    except AccumulatedValidationError:
        return fail(acc, w, mgr, "reconcile", next_cmd("reconcile"))
    except (ValueError, OSError, KeyError) as exc:
        acc.add("RECONCILE_BLOCKED", str(exc)[:300], fix_hint="Run execute first, fix the flagged field, then rerun reconcile.")
        return fail(acc, w, mgr, "reconcile", next_cmd("reconcile"))
    write(w / "verified_formula_snippet.md", r["snippet"])
    write(w / "reconciled_formula_audit.json", r)
    TraceLogger(w).log(reconciled=digest(r))
    mgr.record_step_ok("reconcile", next_cmd=next_cmd("compile"))
    print(
        trunc(
            dump(
                dict(
                    step="reconcile",
                    partial_required=r["partial_required"],
                    sha256=core_hash(r["snapshot"]),
                    next_cmd=next_cmd("compile"),
                )
            )
        )
    )
    return 0


def cmd_compile(args, ctx):
    w, i, o, mgr = ctx
    if getattr(args, "draft_report", None):
        write(w / "draft.md", Path(args.draft_report).read_text("utf8"))
    flags = []
    if not getattr(args, "no_append_missing_claims", False):
        flags.append("--append-missing-claims")
    if getattr(args, "projection", None):
        flags += ["--projection", str(args.projection)]
    proc = run_stage("contract_compiler", i, w, o, *flags)
    if proc.returncode:
        acc = ErrorAccumulator("compile")
        stage_error(acc, proc, "COMPILE_BLOCKED", "Fix the flagged draft/claim/projection field, then rerun compile.")
        return fail(acc, w, mgr, "compile", next_cmd("compile"))
    diag_write(w, "compiled", "partial", [], [], next_cmd("audit"))
    mgr.record_step_ok("compile", artifacts={"candidate": "candidate.json"}, next_cmd=next_cmd("audit"))
    print(trunc(proc.stdout.strip() or dump(dict(step="compile", ok=True))))
    return 0


def cmd_audit(args, ctx):
    w, i, o, mgr = ctx
    proc = run_stage("consistency_auditor", i, w, o)
    gate = load(w / "gate_report.json") if (w / "gate_report.json").exists() else {}
    if proc.returncode:
        acc = ErrorAccumulator("audit")
        for e in gate.get("blocking_issues") or [proc.stderr.strip()[:300]]:
            acc.add("AUDIT_GATE", str(e)[:300], fix_hint="Fix the flagged artifact or brief, then rerun audit.")
        return fail(acc, w, mgr, "audit", next_cmd("audit"), write_diag=False)
    mgr.record_step_ok("audit", artifacts={"gate_report": "gate_report.json"}, status=gate.get("status", "complete"))
    core = load(w / "candidate.json")["full"]["core_sha256"]
    print(trunc(dump(dict(step="audit", status=gate.get("status"), gates=len(gate.get("gates", {})), sha256=core))))
    return 0


def cmd_status(args, ctx):
    w, i, o, mgr = ctx
    st = mgr.load() if mgr.exists() else {}
    diag = load(w / "partial_diagnostics.json") if (w / "partial_diagnostics.json").exists() else {}
    gate = load(w / "gate_report.json") if (w / "gate_report.json").exists() else {}
    view = dict(
        case_id=st.get("case_id"),
        status=st.get("status"),
        current_step=st.get("current_step"),
        completed_steps=st.get("completed_steps"),
        failed_step=st.get("failed_step"),
        blocking_issues=st.get("blocking_issues", [])[:8],
        resume_from_hint=st.get("resume_from_hint"),
        next_cmd=st.get("next_cmd"),
        gate_status=gate.get("status"),
        uncomputed_required_fields=diag.get("uncomputed_required_fields", []),
    )
    print(trunc(json.dumps(view, ensure_ascii=False, indent=1)))
    return 0


def cmd_inspect(args, ctx):
    w, i, o, mgr = ctx
    inv = load(w / "formula_inventory.json")
    flag = ""
    if args.summary:
        st = mgr.load() if mgr.exists() else {}
        items = [
            dict(
                case_id=inv["case_id"],
                missing_branch_detected=inv["missing_branch_detected"],
                counts={k: len(inv[k]) for k in ("assets", "formulas", "tables", "metrics", "paragraph_chunks")},
                current_step=st.get("current_step"),
                completed_steps=st.get("completed_steps"),
                next_cmd=st.get("next_cmd"),
            )
        ]
        flag = " --summary"
    elif args.state:
        items = [
            mgr.load() if mgr.exists() else {},
            load(w / "partial_diagnostics.json") if (w / "partial_diagnostics.json").exists() else {},
        ]
        flag = " --state"
    elif args.contract:
        items = [contract(inv["case"])[0]]
        flag = " --contract"
    elif args.dict:
        items = [
            dict(
                units=sorted(RULES["unit_dimensions_and_conversions"]),
                definition_tiers=RULES["variable_definition_tiers"],
            )
        ]
        flag = " --dict"
    elif args.protocol:
        items = list(inv["workflows"])
        if inv["case"].get("question"):
            items.append(dict(question=inv["case"]["question"]))
        flag = " --protocol"
    else:
        kinds = dict(
            list="assets",
            artifacts="assets",
            faults="assets",
            formulas="formulas",
            tables="tables",
            metrics="metrics",
            conditions="metrics",
            workflows="workflows",
        )
        key = next((k for k in kinds if getattr(args, k)), None)
        rows = inv["formulas" if args.formula else kinds.get(key, "paragraph_chunks")]
        flag = (" --" + key) if key else ""
        items = []
        for r in rows:
            x = as_dict(r)
            if any(
                val and x.get(k) != val
                for k, val in [("doc_id", args.doc), ("paragraph_id", args.para), ("formula_id", args.formula)]
            ):
                continue
            if args.faults and not x.get("issues"):
                continue
            if args.artifacts and "artifacts/" not in x.get("relative", ""):
                continue
            if args.formulas or args.list:
                x = {k: v for k, v in x.items() if k not in ("ast", "records", "structure_signature")}
            items.append(x)
    res = bounded_io.paginate_items(
        items,
        offset=args.offset,
        limit=args.limit,
        max_chars=min(args.max_chars, 3200),
        cursor=args.cursor,
        search=args.search,
        regex=args.regex,
        cmd_prefix=ENTRY + " inspect --work \"$W\"" + flag,
    )
    print(res["rendered"])
    return 0


def cmd_run_auto(args, ctx):
    w, i, o, mgr = ctx
    st = mgr.load() if mgr.exists() else {}
    done = set(st.get("completed_steps") or [])
    plan_path = args.plan or (str(w / "plan.json") if (w / "plan.json").exists() else (str(w / PLAN_FILE) if (w / PLAN_FILE).exists() else None))
    if args.resume_from:
        start = normalize_step_name(args.resume_from)
    else:
        start = next((s for s in STEPS if s not in done), "audit")
        if plan_path and Path(plan_path).is_file():
            lock_path = w / "formula_plan_lock.json"
            if not lock_path.is_file() or load(Path(plan_path)) != load(lock_path).get("plan"):
                if STEPS.index(start) > STEPS.index("plan"):
                    start = "plan"
        if (args.payload or args.draft) and STEPS.index(start) > STEPS.index("reconcile"):
            start = "reconcile"
    idx = STEPS.index(start)
    exec_plan = plan_path if (start == "execute" and plan_path and Path(plan_path).is_file()) else None
    seq = [
        ("bootstrap", cmd_bootstrap, dict()),
        ("inventory", cmd_inventory, dict(bootstrap=True, stdlib_only=args.stdlib_only)),
        ("plan", cmd_plan, dict(emit_skeleton=False, plan=plan_path)),
        ("execute", cmd_execute, dict(review_overlay=args.review_overlay, stdlib_only=args.stdlib_only, resume_from=None, rollback_to=None, plan=exec_plan)),
        ("reconcile", cmd_reconcile, dict(payload=args.payload, draft=args.draft, scaffold_draft=False)),
        ("compile", cmd_compile, dict(projection=args.projection, draft_report=None, no_append_missing_claims=False)),
        ("audit", cmd_audit, dict()),
    ]
    for name, fn, kw in seq:
        if STEPS.index(name) < idx:
            continue
        if name == "plan" and plan_path is None:
            rc = cmd_plan(argparse.Namespace(emit_skeleton=True, plan=None), ctx)
            if rc:
                return rc
            inv = load(w / "formula_inventory.json")
            pub = [f for f in inv["formulas"] if not f.get("catalog") and f.get("latex")]
            summary_view = dict(
                step="run-auto",
                paused="plan_authoring",
                case_id=inv["case_id"],
                missing_branch_detected=inv["missing_branch_detected"],
                formulas=[
                    dict(
                        formula_id=f["formula_id"],
                        anchor=f"{f['doc_id']}:{f['source_id']}:{f['paragraph_id']}",
                        latex=f.get("latex", "")[:80],
                        symbols=extract_symbols(f.get("ast"), f.get("latex", "")),
                    )
                    for f in pub[:8]
                ],
                tables=[dict(table_id=t["table_id"], name=t["name"], columns=t["rows"][0] if t.get("rows") else []) for t in inv["tables"][:5]],
                files=["plan_skeleton.json", "payload_skeleton.json", "skeleton_hints.json", "draft_scaffold.md"],
                next_cmd='python3 -B "$S/scripts/skill_runner.py" run-auto --work "$W" --plan "$W/plan.json" --payload "$W/payload.json" --draft "$W/draft.md" --resume-from plan',
            )
            print(trunc(dump(summary_view)))
            return 0
        rc = fn(argparse.Namespace(**kw), ctx)
        if rc:
            return rc
    return 0


HANDLERS = dict(
    bootstrap=cmd_bootstrap,
    inventory=cmd_inventory,
    inspect=cmd_inspect,
    plan=cmd_plan,
    execute=cmd_execute,
    reconcile=cmd_reconcile,
    compile=cmd_compile,
    audit=cmd_audit,
    status=cmd_status,
)
HANDLERS["run-auto"] = cmd_run_auto


def build_parser():
    p = argparse.ArgumentParser(description="S25 Card A single-entry state machine")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, need_io=False):
        sp.add_argument("--work", required=True)
        sp.add_argument("--input", required=need_io)
        sp.add_argument("--output", required=need_io)

    common(sub.add_parser("bootstrap"), need_io=True)
    sp = sub.add_parser("inventory")
    common(sp)
    sp.add_argument("--bootstrap", action="store_true")
    sp.add_argument("--stdlib-only", action="store_true")
    sp = sub.add_parser("inspect")
    common(sp)
    for k in "summary list artifacts faults formulas tables metrics conditions workflows protocol dict contract state".split():
        sp.add_argument("--" + k, action="store_true")
    for k in "formula doc para search cursor".split():
        sp.add_argument("--" + k)
    sp.add_argument("--regex", action="store_true")
    for k, v in dict(limit=20, offset=0, max_chars=3200).items():
        sp.add_argument("--" + k.replace("_", "-"), type=int, default=v)
    sp = sub.add_parser("plan")
    common(sp)
    sp.add_argument("--emit-skeleton", action="store_true")
    sp.add_argument("--plan")
    sp.add_argument("--reuse-plan", action="store_true")
    sp = sub.add_parser("execute")
    common(sp)
    sp.add_argument("--plan")
    sp.add_argument("--review-overlay")
    sp.add_argument("--rollback-verify", action="store_true")
    sp.add_argument("--resume-from")
    sp.add_argument("--rollback-to")
    sp.add_argument("--stdlib-only", action="store_true")
    sp = sub.add_parser("reconcile")
    common(sp)
    sp.add_argument("--scaffold-draft", action="store_true")
    sp.add_argument("--payload")
    sp.add_argument("--draft")
    sp = sub.add_parser("compile")
    common(sp)
    sp.add_argument("--draft-report")
    sp.add_argument("--projection")
    sp.add_argument("--append-missing-claims", action="store_true")
    sp.add_argument("--no-append-missing-claims", action="store_true")
    common(sub.add_parser("audit"))
    common(sub.add_parser("status"))
    sp = sub.add_parser("run-auto")
    common(sp)
    sp.add_argument("--plan")
    sp.add_argument("--payload")
    sp.add_argument("--draft")
    sp.add_argument("--review-overlay")
    sp.add_argument("--projection")
    sp.add_argument("--resume-from")
    sp.add_argument("--stdlib-only", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        w = Path(args.work).absolute()
        mgr = StateManager(w)
        saved = mgr.load() if mgr.exists() else {}
        paths = saved.get("paths") or {}
        i = getattr(args, "input", None) or paths.get("input")
        o = getattr(args, "output", None) or paths.get("output")
        if not i or not o:
            print("bootstrap first: skill_runner.py bootstrap --work W --input I --output O", file=sys.stderr)
            return 2
        i, o = Path(i).absolute(), Path(o).absolute()
        bounded_io.separate(w, i, o)
        bounded_io.set_batch_roots(w, i, o, ROOT)
        common._batch_roots.clear()
        common._batch_roots.update({i, w, o})
        mkdir(w)
        mkdir(o)
        return HANDLERS[args.cmd](args, (w, i, o, mgr))
    except Exception as exc:
        print(str(exc)[:480], file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
