import copy

from common import *
from formula_reconciler import reconcile
from derivation_and_numerical_verifier import portable, core_hash
from harness_core.bounded_io import md_table

REPORT = "formula_audit_report.md"
BRIEF = "final_reply_brief.md"
MATRIX = "formula_and_variable_matrix.csv"
AUDIT = "derivation_and_recalc_audit.csv"
REPRO = "repro_formula_audit.py"
SNAP = "formula_snapshot.json"
TRACE = "tool_trace.json"
RESULT_BYTE_LIMIT = 72000
RESULT_TARGET_BYTES = 62000
INDEX_FULL_REL = "_index/result_full.json"
DETAIL_ARRAYS = (
    "parsed_formulas",
    "variable_table",
    "derivation_chains",
    "numerical_checks",
    "verified_reported_metrics_and_conditions",
    "catalog_links",
    "review_changes",
)
CORE_PROTECTED = frozenset(
    {
        "case_id",
        "status",
        "summary",
        "sources",
        "uncertainty",
        "limitations",
        "change_records",
        "conservation_summary",
        "core_sha256",
        "missing_branch_detected",
        "anti_zero_fill_lock",
        "anti_backderivation_lock",
        "abstained_branches",
    }
)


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


DELIVERABLES = [
    "result.json",
    REPORT,
    MATRIX,
    AUDIT,
    TRACE,
    BRIEF,
    SNAP,
    REPRO,
]


def render_brief(inv, v, state, uncertainty, limitations, snippet, errors=()):
    findings = [snippet.splitlines()[0]]
    for x in v.get("numerical_checks", []):
        if x.get("diagnosis") == "unit_scale_error" and x.get("scale_ratio"):
            findings.append(
                f"{x['case_id']}: computed_value={x.get('computed_value')} {x.get('reported_unit', '')}"
                f" vs reported_value={x.get('reported_value')}, scale_ratio={x['scale_ratio']} (kJ/J 单位量级告警)"
            )
    findings += snippet.splitlines()[1:]
    findings += [
        x["branch"] + " · insufficient_evidence · " + ", ".join(x["missing_objects"])
        for x in v.get("missing_branch_audit", {}).get("abstained_branches", [])
    ]
    gaps = list(uncertainty[:1]) + list(limitations[:1])
    if errors:
        gaps.append(f"blocking gates: {len(errors)} (see gate_report.json)")
    for cap in (2400, 2000, 1600, 1200, 900):
        s = compile_final_reply_brief(
            status=state,
            deliverables=DELIVERABLES,
            findings=findings,
            warnings_or_gaps=gaps,
            max_chars=cap,
            max_tokens=380,
        )
        if brief_fits(s):
            return s
    return brief([state, snippet.splitlines()[0]]) + "\n"


def signature_text(f):
    sig = as_dict(f.get("structure_signature"))

    def cell(v):
        if isinstance(v, list):
            return ", ".join(str(x) for x in v) or "none"
        if isinstance(v, dict):
            return "; ".join(f"{k}:{cell(x)}" for k, x in sorted(v.items())) or "none"
        return str(v)

    return "; ".join(f"{k}={cell(v)}" for k, v in sorted(sig.items())) or "unreported"


def scale_alerts(checks):
    out = []
    for x in checks:
        ratio = x.get("scale_ratio")
        diag = x.get("diagnosis")
        if diag == "unit_scale_error" and ratio:
            label = " (kJ/J)" if str(ratio).split(".")[0] == "1000" else ""
            out.append(f"> **⚠️ {ratio}× 单位量级告警{label}**")
            out.append(
                f"> {x['case_id']}: computed_value={x.get('computed_value')} {x.get('reported_unit', '')}"
                f" vs reported_value={x.get('reported_value')}；scale_ratio={ratio}；diagnosis={diag}。"
                "请核查记录单位（如 kJ 与 J）后再下结论。"
            )
        elif diag in ("sign_error", "magnitude_mismatch"):
            out.append(f"> **⚠️ 复算异常告警 ({diag})**")
            out.append(
                f"> {x['case_id']}: computed_value={x.get('computed_value')} {x.get('reported_unit', '')}"
                f" vs reported_value={x.get('reported_value')}；diagnosis={diag}。"
            )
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



def _json_utf8_bytes(value):
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _packed_utf8_bytes(value):
    return max(_json_utf8_bytes(value), len((dump(value) + "\n").encode("utf-8")))


def _clip_str(value, limit):
    if isinstance(value, str) and len(value) > limit:
        return value[: max(0, limit - 3)] + "..."
    return value


def _slim_item(key, item, aggressive=False, ultra=False):
    if not isinstance(item, dict):
        return _clip_str(item, 90 if ultra else (180 if aggressive else 280))
    if key == "parsed_formulas":
        drop = {"ast", "tex_math"}
        if aggressive:
            drop |= {"structure_signature", "sec_id", "label", "tex_comparison"}
        if ultra:
            drop |= {"catalog", "issue"}
        row = {k: v for k, v in item.items() if k not in drop}
        if "latex" in row:
            row["latex"] = _clip_str(row["latex"], 80 if ultra else (140 if aggressive else 260))
        return row
    if key == "variable_table":
        drop = (
            {"evidence_quote"}
            if not aggressive
            else {"evidence_quote", "basis", "doc_id", "source_id", "paragraph_id", "evidence_anchor"}
        )
        if ultra:
            drop |= {"range", "unit", "definition"}
        row = {k: v for k, v in item.items() if k not in drop}
        for field in ("definition", "basis"):
            if field in row:
                row[field] = _clip_str(row[field], 70 if ultra else (120 if aggressive else 200))
        return row
    if key == "derivation_chains":
        drop = (
            {"evidence_quote"}
            if not aggressive
            else {"evidence_quote", "assumptions", "approximations", "boundary_conditions", "depends_on", "evidence_anchor"}
        )
        if ultra:
            drop |= {"operation"}
        row = {k: v for k, v in item.items() if k not in drop}
        if "operation" in row:
            row["operation"] = _clip_str(row["operation"], 70 if ultra else (120 if aggressive else 200))
        for field in ("assumptions", "approximations", "boundary_conditions"):
            if isinstance(row.get(field), list):
                row[field] = [_clip_str(x, 60 if ultra else 100) for x in row[field][: (1 if ultra else 3)]]
        return row
    if key == "numerical_checks":
        drop = {"intermediates", "evidence_quote"}
        if aggressive:
            drop |= {
                "inputs",
                "expression",
                "abs_diff",
                "rel_diff",
                "order_of_magnitude_diff",
                "evidence_anchor",
            }
        if ultra:
            drop |= {"scale_ratio", "reported_unit"}
        row = {k: v for k, v in item.items() if k not in drop}
        if not aggressive and isinstance(row.get("inputs"), dict):
            row["inputs"] = {
                k: (
                    {ik: iv for ik, iv in ivs.items() if ik in ("value", "unit", "delta")}
                    if isinstance(ivs, dict)
                    else ivs
                )
                for k, ivs in row["inputs"].items()
            }
        return row
    if key == "verified_reported_metrics_and_conditions":
        row = dict(item)
        if ultra:
            row = {k: v for k, v in row.items() if k in ("evidence_anchor", "evidence_quote", "metric", "value", "condition")}
        if "evidence_quote" in row:
            row["evidence_quote"] = _clip_str(row["evidence_quote"], 70 if ultra else (120 if aggressive else 200))
        return row
    if key == "review_changes":
        if aggressive:
            edit = as_dict(item.get("edit"))
            return {k: edit.get(k) for k in ("section", "index", "evidence_anchor") if k in edit}
        return {k: v for k, v in item.items() if k != "superseded"}
    if key == "claims":
        row = dict(item)
        if "text" in row:
            row["text"] = _clip_str(row["text"], 80 if ultra else (140 if aggressive else 220))
        if isinstance(row.get("evidence_anchors"), list):
            row["evidence_anchors"] = row["evidence_anchors"][: (1 if ultra else 4)]
        return row
    if key == "workflow_responses":
        row = dict(item)
        if "response" in row:
            row["response"] = _clip_str(row["response"], 80 if ultra else (140 if aggressive else 220))
        return row
    if key == "sources":
        row = dict(item)
        if isinstance(row.get("issues"), list):
            row["issues"] = row["issues"][: (1 if ultra else 3)]
        return row
    return item


def _prioritized_slice(key, rows, limit, priority_formulas=()):
    if len(rows) <= limit:
        return rows
    if key == "numerical_checks":
        ordered = sorted(
            rows,
            key=lambda x: (
                0 if isinstance(x, dict) and x.get("diagnosis") != "verified_within_tolerance" else 1
            ),
        )
        return ordered[:limit]
    if key in ("parsed_formulas", "variable_table") and priority_formulas:
        pset = set(priority_formulas)
        ordered = sorted(
            rows,
            key=lambda x: (0 if isinstance(x, dict) and x.get("formula_id") in pset else 1),
        )
        return ordered[:limit]
    if key == "derivation_chains":
        ordered = sorted(
            rows,
            key=lambda x: (0 if isinstance(x, dict) and x.get("status") != "verified" else 1),
        )
        return ordered[:limit]
    return rows[:limit]


def compact_result_for_budget(result, schema, raw_bytes, emit_index=True):
    out = copy.deepcopy(result)
    required = {
        k
        for group in schema_choices(schema, schema)
        for s in group
        for k in as_list(s.get("required"))
    }
    priority_formulas = tuple(
        x.get("formula_id")
        for x in as_list(result.get("numerical_checks"))
        if isinstance(x, dict) and x.get("diagnosis") != "verified_within_tolerance" and x.get("formula_id")
    )

    def valid(cand):
        return not validate_against_contract(cand, schema)

    def try_set(cur, key, value):
        cand = dict(cur)
        cand[key] = value
        return (cand, True) if valid(cand) else (cur, False)

    def try_drop(cur, key):
        if key not in cur or key in required or key in CORE_PROTECTED or key in DETAIL_ARRAYS or key == "index_refs":
            return cur, False
        cand = dict(cur)
        del cand[key]
        return (cand, True) if valid(cand) else (cur, False)

    counts = {k: len(result[k]) for k in DETAIL_ARRAYS if isinstance(result.get(k), list)}
    if emit_index:
        index_ref = {
            "result_full": INDEX_FULL_REL,
            "formula_snapshot": SNAP,
            "formula_audit_report": REPORT,
            "matrix_csv": MATRIX,
            "audit_csv": AUDIT,
            "compacted": True,
            "original_bytes": raw_bytes,
            "full_counts": counts,
        }
        out, _ = try_set(out, "index_refs", index_ref)
        if isinstance(out.get("change_records"), list):
            marker = "result_compacted_to_" + INDEX_FULL_REL
            if marker not in out["change_records"]:
                out, _ = try_set(out, "change_records", out["change_records"] + [marker])

    def sync_missing_audit(cur):
        mba = cur.get("missing_branch_audit")
        if not isinstance(mba, dict):
            return cur
        slim_mba = dict(mba)
        if "verified_reported_metrics_and_conditions" in cur and isinstance(
            slim_mba.get("verified_reported_metrics_and_conditions"), list
        ):
            slim_mba["verified_reported_metrics_and_conditions"] = cur[
                "verified_reported_metrics_and_conditions"
            ]
        if isinstance(slim_mba.get("abstained_branches"), list) and "abstained_branches" in cur:
            slim_mba["abstained_branches"] = cur["abstained_branches"]
        cur, ok = try_set(cur, "missing_branch_audit", slim_mba)
        if not ok and isinstance(slim_mba.get("verified_reported_metrics_and_conditions"), list) and slim_mba["verified_reported_metrics_and_conditions"]:
            slim_mba["verified_reported_metrics_and_conditions"] = slim_mba["verified_reported_metrics_and_conditions"][:1]
            cur, _ = try_set(cur, "missing_branch_audit", slim_mba)
        return cur

    def finalize(cur):
        if emit_index and isinstance(cur.get("index_refs"), dict):
            ref = dict(cur["index_refs"])
            ref["retained_counts"] = {k: len(cur[k]) for k in DETAIL_ARRAYS if isinstance(cur.get(k), list)}
            cand, ok = try_set(cur, "index_refs", ref)
            if ok and _packed_utf8_bytes(cand) <= RESULT_BYTE_LIMIT:
                cur = cand
        require(_packed_utf8_bytes(cur) <= RESULT_BYTE_LIMIT, f"compacted result exceeds {RESULT_BYTE_LIMIT} B")
        return cur

    for aggressive in (False, True):
        for key in DETAIL_ARRAYS:
            if isinstance(out.get(key), list) and out[key]:
                out, _ = try_set(out, key, [_slim_item(key, x, aggressive) for x in out[key]])
                if key == "verified_reported_metrics_and_conditions":
                    out = sync_missing_audit(out)
                if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                    return finalize(out)
        out = sync_missing_audit(out)
        if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
            return finalize(out)

    for limit in (32, 16, 8, 4, 2, 1):
        for key in DETAIL_ARRAYS:
            if isinstance(out.get(key), list) and len(out[key]) > limit:
                out, _ = try_set(out, key, _prioritized_slice(key, out[key], limit, priority_formulas))
                if key == "verified_reported_metrics_and_conditions":
                    out = sync_missing_audit(out)
                if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                    return finalize(out)

    for key in ("claims", "workflow_responses", "sources", "advisory_issues", "blocking_issues"):
        if isinstance(out.get(key), list) and out[key]:
            out, _ = try_set(out, key, [_slim_item(key, x, True) for x in out[key]])
            if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                return finalize(out)
    for limit in (12, 4, 1):
        for key in ("claims", "workflow_responses", "advisory_issues", "blocking_issues", "sources"):
            if isinstance(out.get(key), list) and len(out[key]) > limit:
                out, _ = try_set(out, key, out[key][:limit])
                if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                    return finalize(out)

    for key in (*DETAIL_ARRAYS, "claims", "workflow_responses", "sources"):
        if isinstance(out.get(key), list) and out[key]:
            out, _ = try_set(out, key, [_slim_item(key, x, True, ultra=True) for x in out[key]])
            if key == "verified_reported_metrics_and_conditions":
                out = sync_missing_audit(out)
            if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                return finalize(out)

    for key in list(out):
        if key not in CORE_PROTECTED and key not in required and key not in DETAIL_ARRAYS and key != "index_refs":
            if _packed_utf8_bytes(out[key]) > 1500:
                out, _ = try_drop(out, key)
                if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                    return finalize(out)

    for key in ("uncertainty", "limitations", "change_records"):
        if isinstance(out.get(key), list) and out[key]:
            kept = [_clip_str(x, 140) for x in out[key][:4]]
            if emit_index and key == "change_records":
                marker = "result_compacted_to_" + INDEX_FULL_REL
                if marker not in kept:
                    kept = kept[:3] + [marker]
            out, _ = try_set(out, key, kept)
            if _packed_utf8_bytes(out) <= RESULT_TARGET_BYTES:
                return finalize(out)

    if isinstance(out.get("summary"), str) and len(out["summary"]) > 400:
        out, _ = try_set(out, "summary", _clip_str(out["summary"], 350))
    return finalize(out)


def bounded_downgrade(obj, schema, errors):
    dg = downgrade(obj, schema, [str(e)[:180] for e in errors[:8]])
    raw_bytes = _packed_utf8_bytes(dg)
    if raw_bytes <= RESULT_BYTE_LIMIT:
        return dg
    return compact_result_for_budget(dg, schema, raw_bytes, emit_index=False)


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
    for k in sorted(values.keys() & obj.keys()):
        require(values[k] == obj[k] or k == "summary", "protected field " + k)
    result = project(
        with_status({**obj, **values}, schema, not partial), schema, r["snippet"].splitlines()[0]
    )
    raw_bytes = _packed_utf8_bytes(result)
    full_result = None
    if raw_bytes > RESULT_BYTE_LIMIT:
        full_result = copy.deepcopy(result)
        result = compact_result_for_budget(result, schema, raw_bytes)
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
        "## 2 公式结构与原文坐标",
        md_table(
            ["公式 ID & 原文坐标", "$$LaTeX$$ & MathML 结构指纹"],
            [
                [
                    f"{f['formula_id']} ({f['doc_id']}:{f['source_id']}:{f['paragraph_id']})",
                    f"$${f['latex']}$$ ; {signature_text(f)}",
                ]
                for f in formulas
            ],
        ),
        "## 3 变量定义与三层溯源表",
        md_table(
            ["公式 ID", "符号", "定义层级", "定义", "单位", "范围", "依据坐标"],
            [
                [
                    x["formula_id"],
                    x["symbol"],
                    x["definition_tier"],
                    x.get("definition", "unreported"),
                    x["unit"],
                    x["range"],
                    x.get("evidence_anchor", "—"),
                ]
                for x in vars
            ],
        ),
        "## 4 推导步骤与边界前提",
        md_table(
            ["步骤", "来源→目标", "操作", "假设 / 近似 / 边界", "依据坐标"],
            [
                [
                    x["step_id"],
                    ", ".join(x["from_formula_ids"]) + " → " + x["to_formula_id"],
                    x.get("operation", x["status"]),
                    "假设: "
                    + ("; ".join(x["assumptions"]) or "—")
                    + " / 近似: "
                    + ("; ".join(x["approximations"]) or "—")
                    + " / 边界: "
                    + ("; ".join(x["boundary_conditions"]) or "—"),
                    x["evidence_anchor"],
                ]
                for x in steps
            ],
        ),
        "## 5 数值代入复算与单位量级告警",
        md_table(
            ["代入", "表达式", "计算值", "报告值", "单位", "诊断", "依据坐标"],
            [
                [
                    x["case_id"],
                    x.get("expression", "—"),
                    x.get("computed_value", "—"),
                    x.get("reported_value", "unreported"),
                    x.get("reported_unit", "—"),
                    x["diagnosis"],
                    x.get("evidence_anchor", "—"),
                ]
                for x in checks
            ],
        ),
        *scale_alerts(checks),
    ]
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
        BRIEF: render_brief(
            inv, v, state, obj["uncertainty"], p["limitations"], r["snippet"]
        ),
    }
    if full_result is not None:
        art[INDEX_FULL_REL] = full_result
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
    write(o / "result.json", bounded_downgrade(candidate["result"], schema, ["pending gates"]))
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
