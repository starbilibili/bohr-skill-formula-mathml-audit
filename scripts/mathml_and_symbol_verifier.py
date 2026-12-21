from common import *

TRIPLE = ("source_id", "paragraph_id", "formula_id")


def triple(x):
    return tuple(x.get(k) for k in TRIPLE)


def index_evidence(inv):
    return {r["anchor"]: r for r in inv["paragraph_chunks"]}


def prove(x, ev):
    r = ev.get(x.get("evidence_anchor"))
    require(
        r and quote_in_text(x.get("evidence_quote"), r["text"]),
        "unverified evidence " + str(x.get("evidence_anchor")),
    )
    for k in ("source_id", "paragraph_id"):
        if k in x:
            require(x[k] == r[k], f"mismatched {k}: set {k}={r[k]!r} to match evidence_anchor {x.get('evidence_anchor')}, got {x[k]!r}")
    return r


def zero(x):
    return not isinstance(x, bool) and bool(
        re.fullmatch(r"[+-]?0+(?:\.0*)?(?:[eE][+-]?\d+)?", str(x))
    )


def locks(obj, missing, parent=False):
    # Structured indicators take precedence over free-text heuristics.
    if isinstance(obj, dict):
        marked_keys = (
            "status",
            "state",
            "availability",
            "definition_tier",
            "value_status",
            "data_status",
            "input_status",
            "source",
            "name",
            "reported_value",
        )
        unavailable = any(
            re.search(
                r"missing|absent|unknown|unreported|缺失|未知|未报", str(obj.get(k, "")), re.I
            )
            for k in marked_keys
        )
        unavailable |= any(
            obj.get(k) is True for k in ("missing", "is_missing", "unknown", "absent", "unreported")
        )
        marked = parent or unavailable
        if missing:
            for k, v in obj.items():
                if k in ("evidence_quote", "quote", "sources", "raw"):
                    continue
                if (
                    re.search(
                        r"predictions?|raw_(?:values|data|inputs)|(?:inferred|derived|estimated|imputed|unknown)_values?",
                        k,
                        re.I,
                    )
                    and isinstance(v, (list, int, float, dict))
                    and (v or zero(v))
                ):
                    raise ValueError("anti_backderivation_lock")
                if (
                    re.search(r"(?:formula|equation|expression|latex)", k, re.I)
                    and isinstance(v, str)
                    and re.search(r"[=+*/^\\]", v)
                ):
                    raise ValueError("anti_backderivation_lock")
        for k, v in obj.items():
            low = k.lower()
            if low in ("quote", "evidence_quote", "raw", "sources"):
                continue
            named = bool(re.search("missing|unknown|absent|unreported|未知|缺失", low))
            bad = marked or named
            if not missing:
                # Missing values can coexist with valid zero counts, bounds and indices.
                value_field = bool(re.search(r"(?:^|_)(?:values?|inputs?|data|parameters?|points?)$", low))
                bad = not low.endswith("_count") and (named or parent or (unavailable and value_field))
            if (
                missing
                and v
                and not (
                    isinstance(v, str)
                    and v.casefold()
                    in ("unreported", "absent", "unknown", "insufficient_evidence", "missing")
                )
            ):
                require(
                    low
                    not in (
                        "target_formulas",
                        "substitution_cases",
                        "derivation_steps",
                        "formula",
                        "equation",
                        "latex",
                        "expression",
                        "predictions",
                        "prediction_sequence",
                        "formula_latex",
                        "reconstructed_formula",
                        "predicted_values",
                        "fitted_formula",
                    )
                    and not re.search(
                        r"(?:reconstruct|infer|derive|fit|guess).*?(?:formula|equation|prediction)",
                        low,
                    ),
                    "anti_backderivation_lock",
                )
                if low == "status":
                    require(
                        str(v).lower() not in ("complete", "completed", "ok", "success"),
                        "partial_required",
                    )
            locks(v, missing, bad)
    elif isinstance(obj, list):
        for x in obj:
            locks(x, missing, parent)
    elif parent and zero(obj):
        raise ValueError("anti_zero_fill_lock")
    elif missing and isinstance(obj, str):
        for c in clauses(obj):
            for hit in re.finditer(
                r"(?:未报告|未报|缺失|未知|unknown|missing|unreported|absent).{0,40}?(?:填入?|补为?|设为|记为|代入|=|imput\w*|fill\w*|set to)\s*(?:with|为|成|[:=])?\s*(?:零|zero|0(?:\.0+)?(?![\d.]))",
                c,
                re.I,
            ):
                # The 未 in a missing-data label does not negate the fill operation.
                prefix = re.sub(r"未报告|未报|未知", "", c[: hit.end()])
                require(negated(prefix), "anti_zero_fill_lock")
        require(
            not overclaim_scan(
                obj,
                r"填零|补零|zero[- ]fill\w*",
            ),
            "anti_zero_fill_lock",
        )
        require(
            not overclaim_scan(
                obj,
                r"\bcomplete(?:d)?\b|已全部完成|完整复现|反推|推导出|重构公式|back[- ]?deriv\w*|\\(?:frac|sum|sqrt)"
                r"|(?:\b[xyz]|\b[α-ω]|公式|预测|\b[a-z]\w*\([^)]+\))\s*=\s*[-+.\w(\\]"
                r"|\b[a-z]\s*=\s*[a-z]\w*\b"
                r"|\b[a-z]\w*\s*=\s*(?:\\|\w*\(|[-+]?[\w.]+\s*[*/+^−]\s*[\w(\\]"
                r"|[\w.]+\s+-\s*[\w(\\]|(?:\d+(?:\.\d+)?|[a-z])-(?:\d|[a-z]\b))"
                r"|(?:derived|reconstructed|inferred|fitted) (?:the )?(?:formula|equation|predictions?)",
            ),
            "anti_backderivation_lock",
        )


GREEK = {tex: char for char, tex in RULES["greek_unicode_map"].items() if tex.startswith("\\")}
LATIN = str.maketrans({c: t for c, t in RULES["greek_unicode_map"].items() if len(t) == 1})


def symbol_text(text):
    text = text.translate(LATIN)
    text = re.sub(r"\\[a-zA-Z]+", lambda m: GREEK.get(m[0], m[0]), text)
    text = re.sub(r"([Δδ])\s+([A-Za-z])", r"\1\2", text)
    text = re.sub(r"\\(?:text|mathrm)\{(\w+)\}", r"\1", text)
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\{([A-Za-zα-ωΑ-Ω][A-Za-z0-9]{0,11})\}(?=[_^])", r"\1", text)
    return re.sub(r"([_^])\{(\w)\}", r"\1\2", text)


def contains_symbol(text, symbol):
    # itertext joins script tokens to the base. Only flatten the scripted side
    # of a comparison, so E_a cannot match an explicitly superscripted E^a.
    text, symbol = map(symbol_text, (text, symbol))
    if symbol in text:
        return True

    def flat(s):
        return re.sub(r"[_^](?:\{(\w+)\}|(\w))", r"\1\2", s)

    def token(s, name):
        return re.search(r"(?<![a-zA-Z0-9])" + re.escape(name) + r"(?![a-zA-Z0-9])", s)

    return bool(token(text, flat(symbol)) or token(flat(text), symbol))


def verify(plan, inv):
    missing = inv["missing_branch_detected"]
    locks(plan, missing)
    check_schema(plan, "formula_audit_plan")
    require(
        all(
            plan["integrity_locks"].get(k) is True
            for k in ("anti_zero_fill_lock", "anti_backderivation_lock")
        ),
        "both locks required",
    )
    ev = index_evidence(inv)
    pub = [f for f in inv["formulas"] if not f["catalog"] and f.get("latex")]
    issues = []
    advisory = []
    links = []
    for f in inv["formulas"]:
        if f.get("issue"):
            issues.append(f["formula_id"] + " check representation")
        elif f.get("tex_comparison") == "review":
            advisory.append(f["formula_id"] + " review TeX against MathML")
        if f["catalog"]:
            matches = [
                p
                for p in pub
                if p["formula_id"] == f["formula_id"]
                and p["latex"] == f.get("latex")
                and p["structure_signature"] == f.get("structure_signature")
            ]
            exact = [p for p in matches if triple(f) == triple(p)]
            if exact or len(matches) == 1:
                p = (exact or matches)[0]
                links.append(dict(catalog=triple(f), publisher=triple(p), exact=bool(exact)))
                if not exact:
                    issues.append("catalog metadata differs " + f["formula_id"])
            else:
                issues.append("unmatched catalog " + f["formula_id"])
    targets = plan["target_formulas"]
    require(missing or targets, "select formula targets")
    selected = {}
    for x in targets:
        matches = [
            f for f in pub if triple(f) == triple(x) and f["doc_id"] == x.get("doc_id", f["doc_id"])
        ]
        require(len(matches) == 1, "unknown or ambiguous source triple " + str(triple(x)))
        f = matches[0]
        for k in ("latex", "restored_latex", "reconstructed_latex", "latex_expression"):
            if k in x:
                require(x[k] == f["latex"], "HIERARCHY_FLATTENING_VIOLATION")
        require(f["formula_id"] not in selected, "ambiguous target id")
        selected[f["formula_id"]] = f
    variables = copy.deepcopy(plan["variable_bindings"])
    seen = set()
    for x in variables:
        fid = x["formula_id"]
        key = (fid, x["symbol"])
        require(fid in selected and key not in seen, "unknown variable scope or duplicate")
        seen.add(key)
        f = selected[fid]
        require(x["source_id"] == f["source_id"], "variable source mismatch")
        tier = x["definition_tier"]
        if tier in RULES["variable_definition_tiers"][:2]:
            r = prove(x, ev)
            require(r["doc_id"] == f["doc_id"] and x.get("definition"), "definition missing")
            if tier == "explicit_in_paper":
                require(
                    quote_in_text(x["definition"], x["evidence_quote"]), "definition not quoted"
                )
                require(
                    contains_symbol(x["evidence_quote"], x["symbol"]),
                    "symbol absent from explicit definition",
                )
                for k in ("unit", "range"):
                    if x.get(k) and not str(x[k]).startswith("unreported"):
                        ok = quote_in_text(str(x[k]), x["evidence_quote"])
                        if not ok and k == "unit":
                            from derivation_and_numerical_verifier import unit_in_quote
                            ok = unit_in_quote(str(x[k]), x["evidence_quote"])
                        require(ok, "unsupported " + k)
            else:
                require(x.get("basis"), "inference basis")
        else:
            require(x["paragraph_id"] == f["paragraph_id"], "annotation scope")
        for k in ("unit", "range"):
            x[k] = x.get(k) or "unreported_" + k
    if missing:
        require(plan["missing_branch_declarations"], "declare unavailable branches")
    if selected and not variables:
        issues.append("no variable definitions audited")
    for x in variables:
        f = selected[x["formula_id"]]
        if not contains_symbol(f["latex"], x["symbol"]) and x["symbol"] not in dump(f["ast"]):
            issues.append("check symbol " + x["symbol"] + " in " + x["formula_id"])
    return dict(
        parsed_formulas=pub, variable_table=variables, catalog_links=links,
        blocking_issues=issues, advisory_issues=advisory,
    )


def main(a):
    w = a.work
    inv = inventory(w)
    plan = load(w / "formula_audit_plan.json")
    v = verify(plan, inv)
    lock = dict(plan=plan, verified=v, inventory_sha256=digest(inv))
    write(w / "formula_plan_lock.json", lock)
    write(w / "verified_formulas_and_vars.json", v)
    TraceLogger(w).log(lock=digest(lock))
    return dict(
        formulas=len(v["parsed_formulas"]),
        variables=len(v["variable_table"]),
        issues=v["blocking_issues"][:4],
    )


if __name__ == "__main__":
    run(main)
