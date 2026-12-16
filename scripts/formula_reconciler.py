from common import *
from mathml_and_symbol_verifier import locks, index_evidence
from derivation_and_numerical_verifier import compute, locked, core_hash


def range_norm(s):
    return re.sub(r"((?:Stage|Eqs?\.)\s*[\dIVX]+)\s*-\s*(?=[\dIVX])", r"\1–", s, flags=re.I)


def verify_formula_numbers(text, counts, quotes=(), verified=()):
    errors = []
    formulas = counts.get("parsed_formulas", [])
    variables = counts.get("variable_table", [])
    tables = counts.get("tables", [])
    steps = counts.get("derivation_chains", [])
    total = {
        "公式": len(formulas),
        "变量": len(variables),
        "行": sum(x["row_count"] for x in tables),
        "步骤": len(steps),
        "文件": len(counts.get("assets", [])),
        "复算": len(counts.get("numerical_checks", [])),
    }
    scopes = {}
    for f in formulas:
        fid = f["formula_id"]
        scopes[fid] = {
            "变量": sum(x["formula_id"] == fid for x in variables),
            "公式": 1,
            "步骤": sum(x["to_formula_id"] == fid for x in steps),
        }
    for t in tables:
        scopes[t["table_id"]] = {"行": t["row_count"]}
    for x in steps:
        scopes[x["step_id"]] = {"公式": len(set(x["from_formula_ids"] + [x["to_formula_id"]]))}
    for x in counts.get("assets", []):
        d = x["doc_id"]
        ids = [f["formula_id"] for f in formulas if f["doc_id"] == d]
        scopes[d] = {
            "公式": len(ids),
            "变量": sum(y["formula_id"] in ids for y in variables),
            "行": sum(y["row_count"] for y in tables if y["doc_id"] == d),
        }
    vals = defaultdict(set)

    def collect(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in (
                    "p",
                    "p_raw",
                    "p_adj",
                    "p_adj_holm",
                    "p_adj_fdr_bh",
                    "computed_value",
                    "reported_value",
                    "abs_diff",
                    "rel_diff",
                    "scale_ratio",
                ):
                    try:
                        vals[k].add(Decimal(str(x)))
                    except ArithmeticError:
                        pass
                if k not in TAX["skip"]:
                    collect(x)
        if isinstance(v, list):
            for x in v:
                collect(x)

    collect(counts)
    for k in ("p_raw", "p_adj", "p_adj_holm", "p_adj_fdr_bh"):
        vals["p"].update(vals[k])
    by_scope = defaultdict(lambda: defaultdict(set))
    labels = defaultdict(Counter)
    pkeys = ("p", "p_raw", "p_adj", "p_adj_holm", "p_adj_fdr_bh")
    for t in tables:
        rows = t.get("rows") or [[]]
        tid = t["table_id"]
        for i, k in enumerate(rows[0]):
            if k in pkeys:
                for r in rows[1:]:
                    if len(r) <= i:
                        continue
                    try:
                        value = Decimal(str(r[i]))
                    except ArithmeticError:
                        continue
                    for alias in {k, "p"}:
                        vals[alias].add(value)
                        by_scope[tid][alias].add(value)
                        by_scope[t["doc_id"]][alias].add(value)
            if re.search(r"stage|group|arm|组别|阶段", str(k), re.I):
                labels[tid].update(range_norm(str(r[i])) for r in rows[1:] if len(r) > i and r[i])
    for row in counts.get("numerical_checks", []):
        for k in (
            "computed_value",
            "reported_value",
            "abs_diff",
            "rel_diff",
            "scale_ratio",
            *pkeys,
        ):
            if k in row and row[k] is not None:
                try:
                    value = Decimal(str(row[k]))
                except ArithmeticError:
                    continue
                for alias in {k, "p"} if k in pkeys else {k}:
                    by_scope[row["formula_id"]][alias].add(value)

    def aggregate(c):
        return re.search(
            r"比较|合计|总计|跨表|总体|全局|对比|versus|\bvs\.|combined|overall", c, re.I
        )

    tags = re.compile(
        r"(?<![A-Za-z0-9_])(?:"
        + "|".join(re.escape(k) for k in sorted(scopes, key=len, reverse=True))
        + r"|T\d+)(?![A-Za-z0-9_])"
    )
    for s in prose(text):
        for q in (*quotes, *verified):
            if q and len(q) > 3 and not q.isdigit():
                s = s.replace(q, " ")
        for c in clauses(range_norm(s)):
            for m in re.finditer(r"(公式|变量|文件|步骤|复算|行)总数\s*[:：=为]?\s*(\d+)", c):
                if int(m[2]) != total[m[1]]:
                    errors.append(m[0])
            for m in re.finditer(
                r"(解析|提取|保留|纳入|共计?|合计|总计|验证|识别|kept|extracted)\s*(\d+)\s*(?:个|条|项)?\s*(变量|公式|行|步骤|文件|复算|rows?|variables?|formulas?)",
                c,
                re.I,
            ):
                k = re.sub(
                    "rows?",
                    "行",
                    re.sub("variables?", "变量", re.sub("formulas?", "公式", m[3].lower())),
                )
                context = c[: m.start()]
                ids = [i for i in tags.findall(context) if i]
                agg = aggregate(c)
                valid = [i for i in ids if i in scopes and k in scopes[i]]
                want = total[k]
                if not agg and valid:
                    want = scopes[valid[-1]][k]
                if k == "行" and valid and not agg:
                    group = labels.get(valid[-1], {})
                    named = [
                        name
                        for name in group
                        if re.search(
                            r"(?<![\w–])" + re.escape(name) + r"(?![A-Za-z0-9–])", context, re.I
                        )
                    ]
                    if len(named) == 1:
                        want = group[named[0]]
                if k == "行" and ids and ids[-1] not in scopes:
                    want = None
                if int(m[2]) != want:
                    errors.append(m[0])
            for m in re.finditer(
                r"(?<!\w)(p(?:_raw|_adj(?:_holm|_fdr_bh)?)?|computed_value|reported_value|abs_diff|rel_diff|scale_ratio)\s*=\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)",
                c,
                re.I,
            ):
                k = m[1].lower()
                scoped = [
                    i for i in tags.findall(c[: m.start()]) if i in by_scope and k in by_scope[i]
                ]
                allowed = by_scope[scoped[-1]][k] if scoped and not aggregate(c) else vals[k]
                if Decimal(m[2]) not in allowed:
                    errors.append(m[0])
            for pat in TAX["STRIP_PATTERNS"]:
                c = re.sub(pat, " ", c)
            for k, v in counts.get("conservation_summary", {}).items():
                for m in re.finditer(r"\b" + k + r"\s*[:=]\s*(\d+)", c):
                    if int(m[1]) != v:
                        errors.append(m[0])
    return errors


def reconcile(w):
    inv = inventory(w)
    overlay = load(w / "applied_review.json")
    v = compute(locked(w, inv), inv, overlay)
    row = next(x for x in reversed(TraceLogger(w).rows()) if "snapshot" in x)
    require(
        row["review"] == digest(overlay)
        and row["snapshot"] == digest(v)
        and v == load(w / "formula_snapshot.json") == load(w / "formula_verification_results.json"),
        "conservation or snapshot drift",
    )
    p = load(w / "formula_audit_payload.json")
    check_schema(p, "formula_audit_payload")
    draft = readable(w / "draft.md").read_text("utf8")
    ev = index_evidence(inv)
    ids = set()
    for c in p["claims"]:
        k = c["claim_id"]
        require(re.fullmatch(r"C\d+", k) and k not in ids, "claim id")
        ids.add(k)
        require(
            c["evidence_anchors"] and all(z in ev for z in c["evidence_anchors"]),
            "claim anchor " + k,
        )
        if c.get("evidence_quote"):
            require(
                any(
                    quote_in_text(c["evidence_quote"], ev[z]["text"]) for z in c["evidence_anchors"]
                ),
                "claim quote",
            )
    require(draft.strip(), "empty draft")
    literals = {token for r in ev.values() for token in re.findall(r"\[(C\d+)\]", r["text"])}
    for line in draft.splitlines():
        refs = set(re.findall(r"\[(C\d+)\]", re.sub(r"\x60[^\x60]*\x60", "", line)))
        require(refs <= ids | literals, "unknown claim citation")
        if line.strip() and not line.startswith("#"):
            require(refs & ids, "cite every line")
    m = v["missing_branch_audit"]
    s = v["conservation_summary"]
    partial = bool(
        m["missing_branch_detected"]
        or m["abstained_branches"]
        or v["blocking_issues"]
        or s["unreadable_or_corrupt_files"]
        or s["insufficient_evidence_derivation_steps"]
        or s["abstained_missing_data_count"]
    )
    locks([p, draft], m["missing_branch_detected"])
    if partial:
        require(
            not overclaim_scan(p["contract_values"], r"\bcomplete(?:d)?\b|全部完成"),
            "partial_required",
        )
    authored = [draft, p]
    bad = overclaim_scan(authored)
    if partial:
        bad += overclaim_scan(authored, r"\bcomplete(?:d)?\b|全部完成")
    require(not bad, ["overclaim", bad])
    snippet = f"解析公式总数 {len(v['parsed_formulas'])}，变量总数 {len(v['variable_table'])}，复算总数 {len(v['numerical_checks'])}。"
    for c in v["numerical_checks"]:
        if "computed_value" in c:
            snippet += (
                "\n"
                + c["case_id"]
                + " computed_value="
                + c["computed_value"]
                + " "
                + c["reported_unit"]
                + " "
                + c["diagnosis"]
            )
    errors = verify_formula_numbers(
        [*authored, snippet],
        dict(inv, **v),
        [x.get("evidence_quote") for x in p["claims"]],
        [f["latex"] for f in v["parsed_formulas"]],
    )
    require(not errors, ["numbers", errors])
    return dict(snapshot=v, payload=p, draft=draft, partial_required=partial, snippet=snippet)


def main(a):
    w = a.work
    r = reconcile(w)
    write(w / "verified_formula_snippet.md", r["snippet"])
    write(w / "reconciled_formula_audit.json", r)
    TraceLogger(w).log(reconciled=digest(r))
    return dict(partial_required=r["partial_required"], sha256=core_hash(r["snapshot"]))


if __name__ == "__main__":
    run(main)
