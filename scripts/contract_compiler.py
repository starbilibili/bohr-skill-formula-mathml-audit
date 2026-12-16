from common import *
from formula_reconciler import reconcile
from derivation_and_numerical_verifier import portable, core_hash

REPORT = "formula_audit_report.md"
BRIEF = "final_reply_brief.md"
MATRIX = "formula_and_variable_matrix.csv"
AUDIT = "derivation_and_recalc_audit.csv"
REPRO = "repro_formula_audit.py"
SNAP = "formula_snapshot.json"
TRACE = "tool_trace.json"


def template_backfill(v, ctx):
    if isinstance(v, dict):
        return {k: template_backfill(x, ctx) for k, x in v.items()}
    if isinstance(v, list):
        return [template_backfill(x, ctx) for x in v]
    if isinstance(v, str) and re.fullmatch(r"\{\{[\w.]+\}\}", v):
        x = ctx
        for k in v[2:-2].split("."):
            x = x[int(k)] if isinstance(x, list) else x[k]
        return x
    return v


def brief(items):
    out = ""
    for line in items:
        if brief_fits(out + line + "\n"):
            out += line + "\n"
    return out


def csv_rows(groups):
    rows = [
        dict(kind=k, **{a: b for a, b in r.items() if a not in ("ast", "kind")})
        for k, rs in groups.items()
        for r in rs
    ]
    cols = ["kind"] + sorted({k for r in rows for k in r if k != "kind"})
    s = io.StringIO()
    writer = csv.writer(s)
    writer.writerow(cols)

    def cell(x):
        t = x if isinstance(x, str) else dump(x)
        return "'" + t if re.match(r"^\s*(?:[=@+]|-[^\d])", t) else t

    writer.writerows([[cell(r.get(k, "")) for k in cols] for r in rows])
    return s.getvalue()


def project(obj, schema, summary):
    out = dict(obj)
    for spec in property_specs(schema, "summary"):
        if validate_against_contract(
            out["summary"], spec, root=schema
        ) and not validate_against_contract(summary, spec, root=schema):
            out["summary"] = summary
        for group in schema_choices(spec, schema):
            for s in group:
                ty = s.get("type")
                if "string" in (ty if isinstance(ty, list) else [ty]):
                    out["summary"] = summary
    return prune_closed(out, schema)


def build(inv, r, append, projection):
    v = r["snapshot"]
    p = r["payload"]
    m = v["missing_branch_audit"]
    partial = r["partial_required"]
    schema, notes = contract(inv["case"])
    state = "partial" if partial else "complete"
    findings = [f"[{x['claim_id']}] " + x["text"] for x in p["claims"]]
    missing = [s for s in findings if s.split()[0] not in r["draft"]]
    require(not missing or append, "use --append-missing-claims")
    sources = [
        {k: x[k] for k in ("doc_id", "relative", "sha256", "state", "issues")}
        for x in inv["assets"]
    ]
    summary = dict(
        formulas=len(v["parsed_formulas"]),
        variables=len(v["variable_table"]),
        checks=len(v["numerical_checks"]),
        discrepancies=v["conservation_summary"]["discrepancy_flagged_count"],
    )
    obj = dict(
        **v,
        **m,
        case_id=inv["case_id"],
        status=state,
        summary=summary,
        sources=sources,
        claims=p["claims"],
        workflow_responses=p["workflow_responses"],
        uncertainty=p["uncertainty"] + v["blocking_issues"] + v.get("advisory_issues", []),
        limitations=p["limitations"],
        change_records=[
            "input indexed",
            "evidence checked",
            "SI recomputation",
            "review edits " + str(len(v["review_changes"])),
        ],
        core_sha256=core_hash(v),
    )
    obj["advisory_issues"] = notes + v.get("advisory_issues", [])
    require(obj["uncertainty"], "record uncertainty")
    values = template_backfill({**p["contract_values"], **projection}, obj)
    for k in values.keys() & obj.keys():
        require(values[k] == obj[k] or k == "summary", "protected field " + k)
    result = project(
        with_status({**obj, **values}, schema, not partial), schema, r["snippet"].splitlines()[0]
    )
    formulas = v["parsed_formulas"]
    vars = v["variable_table"]
    steps = v["derivation_chains"]
    checks = v["numerical_checks"]
    lines = [
        "# 公式与原文核验 · " + str(inv["case_id"]),
        "## 1 审计范围",
        r["snippet"],
        r["draft"],
        *missing,
        "## 2 公式结构",
    ]
    for f in formulas:
        lines.extend(
            [
                " / ".join(f[k] for k in ("doc_id", "source_id", "paragraph_id", "formula_id")),
                r"\[" + f["latex"] + r"\]",
            ]
        )
    lines.append("## 3 变量与单位")
    for x in vars:
        lines.append(
            f"- {x['formula_id']} · {x['symbol']} — {x.get('definition', 'unreported')} ({x['definition_tier']}, {x['unit']}, {x['range']}) {x.get('evidence_anchor', '')}"
        )
    lines.append("## 4 推导前提")
    for x in steps:
        lines.append(
            f"- {x['step_id']} · {x['from_formula_ids']} → {x['to_formula_id']} · {x.get('operation', x['status'])} · 假设 {x['assumptions']} · 近似 {x['approximations']} · 边界 {x['boundary_conditions']} [{x['evidence_anchor']}]"
        )
    lines.append("## 5 复算与差异")
    for x in checks:
        lines.append(
            f"- {x['case_id']} · {x.get('expression', '—')} → {x.get('computed_value', '—')} {x.get('reported_unit', '')} · 报告值 {x.get('reported_value', 'unreported')} · {x['diagnosis']} [{x.get('evidence_anchor', '')}]"
        )
    lines += (
        ["## 6 证据与条件"]
        + [s + " " + compact(x["evidence_anchors"]) for s, x in zip(findings, p["claims"])]
        + [
            x["evidence_quote"] + " [" + x["evidence_anchor"] + "]"
            for x in m["verified_reported_metrics_and_conditions"]
        ]
    )
    lines += [
        "## 7 未决项与重放",
        *obj["uncertainty"],
        *p["limitations"],
        *[
            x["branch"] + " · insufficient_evidence · " + ", ".join(x["missing_objects"])
            for x in m["abstained_branches"]
        ],
        "python3 -B repro_formula_audit.py",
    ]
    art = {
        REPORT: "\n\n".join(lines) + "\n",
        MATRIX: csv_rows(
            dict(
                formula=formulas,
                variable=vars,
                metric=m["verified_reported_metrics_and_conditions"],
            )
        ),
        AUDIT: csv_rows(dict(step=steps, check=checks, abstained=m["abstained_branches"])),
        SNAP: v,
        REPRO: portable(v),
        BRIEF: brief(
            [
                state,
                r["snippet"].splitlines()[0],
                *obj["uncertainty"][:1],
                *findings,
                *r["snippet"].splitlines()[1:],
            ]
        ),
    }
    return dict(
        result=result, full=obj, partial_required=partial, append=append, projection=projection
    ), art


def main(a):
    w, o = a.work, a.output
    inv = inventory(w)
    r = reconcile(w)
    require(r == load(w / "reconciled_formula_audit.json"), "reconcile again")
    projection = load(a.projection) if a.projection else {}
    from mathml_and_symbol_verifier import locks

    locks(projection, inv["missing_branch_detected"])
    candidate, art = build(inv, r, a.append_missing_claims, projection)
    write(w / "candidate.json", candidate)
    schema, _ = contract(inv["case"])
    write(o / "result.json", downgrade(candidate["result"], schema, ["pending gates"]))
    for k, x in art.items():
        write(o / k, x)
    log = TraceLogger(w)
    log.log(candidate=digest(candidate), pending=sha(o / "result.json"))
    write(o / TRACE, log.rows())
    return dict(
        pending=True, contract_issues=validate_against_contract(candidate["result"], schema)[:5]
    )


if __name__ == "__main__":
    p = BatchParser()
    p.add_argument("--append-missing-claims", action="store_true")
    p.add_argument("--projection", type=Path)
    run(main, p)
