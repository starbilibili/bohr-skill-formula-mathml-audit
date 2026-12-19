from common import *
from mathml_and_symbol_verifier import locks, index_evidence
from derivation_and_numerical_verifier import compute, locked, core_hash


def range_norm(s):
    return re.sub(r"((?:Stage|Eqs?\.)\s*[\dIVX]+)\s*-\s*(?=[\dIVX])", r"\1–", s, flags=re.I)


BENIGN_PROSE = (
    r"\d+(?:\.\d+)?\s*(?:[x×]|倍)",
    r"\d+\s*(?:名|位|例)\s*(?:受试者|患者|参与者|健康人|subjects?|patients?|participants?)?",
    r"\bAUC\s*[=:]?\s*\d*\.?\d+",
    r"\b\d+(?:\.\d+)?\s*%\s*CI\b",
    r"\bp\s*(?:[<>]=?|≤|≥)\s*\d*\.?\d+",
    r"(?m)^\s*\d+\)\s+",
    r"\b(?:19|20)\d{2}\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?",
    r"\b(?:19|20)\d{2}-\d{1,2}(?:-\d{1,2})?\b",
    r"\b10\.\d{4,9}/\S+",
    r"\b(?:19|20)\d{2}\b",
)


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

    def scope_aliases(s):
        for n, f in enumerate(formulas, 1):
            s = re.sub(r"第\s*" + str(n) + r"\s*个\s*公式", f["formula_id"], s)
            s = re.sub(r"\bFormula\s*" + str(n) + r"\b", f["formula_id"], s, flags=re.I)
        for n, t in enumerate(tables, 1):
            s = re.sub(r"表\s*" + str(n) + r"(?!\d)", t["table_id"], s)
            s = re.sub(r"\bTable\s*" + str(n) + r"\b", t["table_id"], s, flags=re.I)
        return s

    def local_scope(c):
        if "本公式" in c:
            named = [i for i in tags.findall(c) if i in scopes and "公式" in scopes[i]]
            if named:
                c = c.replace("本公式", named[-1])
        return c

    for s in prose(text):
        for q in (*quotes, *verified):
            if q and len(q) > 3 and not q.isdigit():
                s = s.replace(q, " ")
        for c in clauses(range_norm(scope_aliases(s))):
            c = local_scope(c)
            for m in re.finditer(r"(公式|变量|文件|步骤|复算|行)总数\s*[:：=为]?\s*(\d+)", c):
                if int(m[2]) != total[m[1]]:
                    errors.append(m[0])
            for pat in BENIGN_PROSE:
                c = re.sub(pat, " ", c)
            for m in re.finditer(
                r"(解析|提取|保留|纳入|共计?|合计|总计|验证|识别|kept|extracted|retains|retained|keeps|parsed|verified|includes|included|covers|covered)\s*(\d+)\s*(?:个|条|项)?\s*(变量|公式|行|步骤|文件|复算|rows?|variables?|formulas?)",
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
                elif not agg and ids and ids[-1] in scopes and k not in scopes[ids[-1]]:
                    continue
                elif not agg and not valid and not re.search(
                    r"共计?|合计|总计|总体|全局|全部|overall|global|total|all",
                    m[0] + " " + context,
                    re.I,
                ):
                    continue
                if int(m[2]) != want:
                    errors.append(m[0])
            for m in re.finditer(
                r"(?<!\w)(p(?:_raw|_adj(?:_holm|_fdr_bh)?)?|computed_value|reported_value|abs_diff|rel_diff|scale_ratio)\s*=\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)",
                c,
                re.I,
            ):
                k = m[1].lower()
                if c[m.end():].lstrip().startswith("%"):
                    continue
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


def reconcile(w, acc=None):
    def need(ok, msg, hint=""):
        if acc is None:
            require(ok, msg)
        else:
            acc.check(bool(ok), "RECONCILE", str(msg), fix_hint=hint or "Fix the flagged payload/draft field and rerun reconcile.")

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
    if acc is None:
        check_schema(p, "formula_audit_payload")
    else:
        validate_against_contract(
            p, load(ROOT / "schemas/formula_audit_payload.schema.json"), accumulator=acc
        )
        if acc.has_errors:
            raise AccumulatedValidationError(acc)
    draft = readable(w / "draft.md").read_text("utf8")
    ev = index_evidence(inv)
    ids = set()
    for c in p["claims"]:
        k = c["claim_id"]
        need(re.fullmatch(r"C\d+", k) and k not in ids, "claim id", "Use unique claim_id values like C1, C2.")
        ids.add(k)
        anchored = c["evidence_anchors"] and all(z in ev for z in c["evidence_anchors"])
        need(anchored, "claim anchor " + k, "Copy evidence_anchors from skeleton_hints.json anchors.")
        if anchored and c.get("evidence_quote"):
            need(
                any(
                    quote_in_text(c["evidence_quote"], ev[z]["text"]) for z in c["evidence_anchors"]
                ),
                "claim quote",
                "Quote a literal substring of the anchored paragraph.",
            )
    need(draft.strip(), "empty draft", "Write draft.md prose with [C1] citations.")
    literals = {token for r in ev.values() for token in re.findall(r"\[(C\d+)\]", r["text"])}
    for line in draft.splitlines():
        refs = set(re.findall(r"\[(C\d+)\]", re.sub(r"\x60[^\x60]*\x60", "", line)))
        need(refs <= ids | literals, "unknown claim citation", "Cite only declared claim ids like [C1].")
        if line.strip() and not line.startswith("#"):
            need(refs & ids, "cite every line", "Add a [C1]-style citation to each prose line.")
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
    try:
        locks([p, draft], m["missing_branch_detected"])
    except ValueError as exc:
        if acc is None:
            raise
        acc.add("RECONCILE_LOCK", str(exc), fix_hint="Remove back-derived formulas or zero-filled missing values.")
    if partial:
        need(
            not overclaim_scan(p["contract_values"], r"\bcomplete(?:d)?\b|全部完成"),
            "partial_required",
            "Keep status partial while branches are abstained.",
        )
    authored = [draft, p]
    bad = overclaim_scan(authored)
    if partial:
        bad += overclaim_scan(authored, r"\bcomplete(?:d)?\b|全部完成")
    need(not bad, ["overclaim", bad], "Soften causal or completeness claims to the verified scope.")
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
    need(not errors, ["numbers", errors], "Align prose counts and values with the verified snapshot.")
    if acc is not None and acc.has_errors:
        raise AccumulatedValidationError(acc)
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
