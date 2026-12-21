from common import *
from mathml_and_symbol_verifier import verify, prove, index_evidence
import ast, operator, inspect
from decimal import Decimal as D

# BEGIN NUMERIC
Z = (0,) * 7


def number(x):
    v = D(str(x))
    require(v.is_finite() and abs(v.adjusted()) <= 10000, "invalid decimal")
    return v


def unit(u, delta=False):
    x = RULES["unit_dimensions_and_conversions"].get(u)
    require(x, "unit_dimension_mismatch " + str(u))
    f, _, d = x["factor"].partition("/")
    return number(f) / number(d or 1), tuple(x["dim"]), D(0) if delta else number(x["offset"])


def compatible(x, y):
    if x != y and {x, y} == {unit("mg/L")[1], unit("mmol/L")[1]}:
        raise ValueError("unit_dimension_mismatch unconvertible_missing_mw")
    require(x == y, "unit_dimension_mismatch")


def boundary(ok):
    require(ok, "domain_boundary_violated")


def unit_in_quote(u, q):
    if u in ("1", "dimensionless", "fraction"):
        return True
    trans = str.maketrans(
        {"⁻": "-", "¹": "1", "²": "2", "³": "3", "·": "*", "⋅": "*", "℃": "degC", "°": "deg"}
    )
    u = u.translate(trans)
    q = q.translate(trans)
    variants = {u}
    m = re.fullmatch(r"([^/(]+)/\(([^)]+)\)", u) or re.fullmatch(r"([^/]+)/([^/()]+)", u)
    if m:
        num, den = m[1], m[2].split("*")
        if len(den) > 1:
            variants.add(num + "/" + "/".join(den))
        for sep in (" ", "*"):
            for exp in ("^-1", "-1"):
                parts = []
                for p in den:
                    if "^" in p:
                        base_u, pw = p.split("^", 1)
                        inv_pw = pw[1:] if pw.startswith("-") else "-" + pw
                        parts.append(base_u + ("^" if exp.startswith("^") else "") + inv_pw)
                    else:
                        parts.append(p + exp)
                tail = sep.join(parts)
                variants.add(num + sep + tail)
                if num == "1":
                    variants.add(tail)
    return any(
        re.search(r"(?<![A-Za-z])" + re.escape(v) + r"(?![A-Za-z/])", q) for v in variants
    )


def evaluate(expr, inputs, cross=None):
    require(isinstance(expr, str) and len(expr) <= 1500, "expression size")
    tree = ast.parse(expr, mode="eval")
    require(len(list(ast.walk(tree))) <= 180, "expression nodes")
    env = {}
    trail = []
    for name, x in inputs.items():
        factor, dim, offset = unit(x["unit"], x.get("delta", False))
        v = number(x["value"])
        for k, op in [
            ("min", operator.ge),
            ("max", operator.le),
            ("gt", operator.gt),
            ("lt", operator.lt),
        ]:
            if k in x:
                boundary(op(v, number(x[k])))
        v = v * factor + offset
        if name == "T" and dim == Z:
            boundary(v > 0)
        if dim == unit("K")[1] and not x.get("delta"):
            boundary(v > 0)
        env[name] = (v, dim)
        trail.append(dict(symbol=name, si=str(v), dimension=dim))

    def visit(n):
        def done(v, d):
            number(v)
            trail.append(dict(term=ast.get_source_segment(expr, n), si=str(v), dimension=d))
            return v, d

        if isinstance(n, ast.Constant) and type(n.value) in (float, int):
            return number(ast.get_source_segment(expr, n)), Z
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v, d = visit(n.operand)
            return done(-v if isinstance(n.op, ast.USub) else v, d)
        if isinstance(n, ast.BinOp):
            x, a = visit(n.left)
            y, b = visit(n.right)
            if isinstance(n.op, (ast.Add, ast.Sub)):
                compatible(a, b)
                return done(x + y if isinstance(n.op, ast.Add) else x - y, a)
            if isinstance(n.op, (ast.Mult, ast.Div)):
                div = isinstance(n.op, ast.Div)
                boundary(not div or y != 0)
                return done(
                    x / y if div else x * y, tuple(i - j if div else i + j for i, j in zip(a, b))
                )
            if isinstance(n.op, ast.Pow):
                compatible(b, Z)
                boundary(abs(y) <= 1000 and not (x == 0 and y <= 0) and (x >= 0 or y == int(y)))
                require(all(i * y == int(i * y) for i in a), "unit_dimension_mismatch")
                return done(x ** (int(y) if x < 0 else y), tuple(int(i * y) for i in a))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.args and not n.keywords:
            k = n.func.id
            vs = [visit(q) for q in n.args]
            x, a = vs[0]
            if k in ("min", "max"):
                for _, b in vs:
                    compatible(a, b)
                return done((min if k == "min" else max)(v for v, _ in vs), a)
            require(len(vs) == 1, "arity")
            if k == "abs":
                return done(abs(x), a)
            if k == "sqrt":
                boundary(x >= 0)
                require(all(i % 2 == 0 for i in a), "unit_dimension_mismatch")
                return done(x.sqrt(), tuple(i // 2 for i in a))
            compatible(a, Z)
            if k in ("ln", "log", "log10"):
                boundary(x > 0)
                return done(x.log10() if k == "log10" else x.ln(), Z)
            if k == "exp":
                boundary(abs(x) < 20000)
                return done(x.exp(), Z)
            if k in ("sin", "cos", "tan"):
                boundary(abs(x) < D("1e12") and (k != "tan" or abs(math.cos(float(x))) > 1e-14))
                return done(number(getattr(math, k)(float(x))), Z)
        raise ValueError("unsafe or unbound expression")

    value, dim = visit(tree.body)
    if cross is not None:
        cross(tree.body, env, value, expr)
    return value, dim, trail


def recalc(c, cross=None):
    if c.get("status") == "insufficient_evidence":
        require(c.get("missing_objects") and not c.get("expression"), "missing reasons")
        return dict(c, diagnosis="insufficient_evidence")
    x, d, trail = evaluate(c["expression"], c["inputs"], cross)
    scale, out, off = unit(c["reported_unit"], c.get("delta", False))
    compatible(d, out)
    x = (x - off) / scale
    y = number(c["reported_value"])
    tol = RULES["numerical_audit_tolerances"]
    for k in ("claimed_value", "computed_value", "plan_claimed", "claimed_computed_value"):
        if k in c:
            require(
                abs(number(c[k]) - x) <= number(tol["tamper_abs_tol"]),
                "recalculation_tamper_mismatches",
            )
    diff = abs(x - y)
    rel = diff / abs(y) if y else (D(0) if not x else None)
    ratio = max(abs(x / y), abs(y / x)) if x and y else None
    order = ratio.log10() if ratio else None
    if rel is not None and rel <= number(tol["default_rel_tol"]):
        diag = "verified_within_tolerance"
    elif x * y < 0:
        diag = "sign_error"
    elif (
        ratio
        and any(abs(ratio / i - 1) < D("1e-4") for i in (60, 100, 1000, 3600))
        or diff == D("273.15")
        and d == unit("K")[1]
    ):
        diag = "unit_scale_error"
    elif order is not None and order >= number(tol["order_of_magnitude_alert_log10"]):
        diag = "magnitude_mismatch"
    else:
        diag = "recalculation_mismatch"
    return dict(
        c,
        computed_value=str(x),
        abs_diff=str(diff),
        rel_diff=str(rel) if rel is not None else None,
        order_of_magnitude_diff=str(order) if order is not None else None,
        scale_ratio=str(ratio) if ratio else None,
        diagnosis=diag,
        intermediates=trail,
    )


# END NUMERIC


def crosscheck(diffs):
    def check(node, env, value, expr):
        try:
            import sympy as sp

            def walk(n):
                if isinstance(n, ast.Constant):
                    return sp.Float(ast.get_source_segment(expr, n), 35)
                if isinstance(n, ast.Name):
                    return sp.Float(str(env[n.id][0]), 35)
                if isinstance(n, ast.UnaryOp):
                    return (-1 if isinstance(n.op, ast.USub) else 1) * walk(n.operand)
                if isinstance(n, ast.BinOp):
                    return {
                        ast.Add: operator.add,
                        ast.Sub: operator.sub,
                        ast.Mult: operator.mul,
                        ast.Div: operator.truediv,
                        ast.Pow: operator.pow,
                    }[type(n.op)](walk(n.left), walk(n.right))
                return dict(
                    ln=sp.log,
                    log=sp.log,
                    log10=lambda x: sp.log(x, 10),
                    sqrt=sp.sqrt,
                    exp=sp.exp,
                    abs=abs,
                    min=min,
                    max=max,
                    sin=sp.sin,
                    cos=sp.cos,
                    tan=sp.tan,
                )[n.func.id](*map(walk, n.args))

            diffs.append(abs(value - D(str(sp.N(walk(node), 30)))))
        except Exception:
            pass

    return check


def dag(plan, ev, targets):
    edges = defaultdict(set)
    steps = []
    seen = set()
    for x in plan["derivation_steps"]:
        dest = x["to_formula_id"]
        require(
            x["step_id"] not in seen
            and dest in targets
            and set(x["from_formula_ids"]) <= targets.keys(),
            "step reference",
        )
        require(set(x.get("depends_on") or []) <= seen, "forward or cyclic step")
        seen.add(x["step_id"])
        r = prove(x, ev)
        require(r["source_id"] == targets[dest]["source_id"], "step source")
        edges[dest].update(x["from_formula_ids"])
        state = x.get("status", "verified")
        require(
            state in ("verified", "insufficient_evidence")
            and (x.get("operation") or state == "insufficient_evidence"),
            "step operation",
        )
        steps.append(
            dict(x, status=state, source_id=r["source_id"], paragraph_id=r["paragraph_id"])
        )
    visited = set()

    def visit(k, path):
        require(k not in path, "cyclic derivation")
        if k not in visited:
            for src in edges[k]:
                visit(src, path | {k})
            visited.add(k)

    for k in targets:
        visit(k, set())
    return steps


def compute(lock, inv, overlay=None, cross=None):
    plan = copy.deepcopy(lock["plan"])
    inv = copy.deepcopy(inv)
    ev = index_evidence(inv)
    changes = []
    for edit in (overlay or {}).get("replacements", []):
        prove(edit, ev)
        section = edit["section"]
        require(
            section in ("variable_bindings", "substitution_cases", "derivation_steps"),
            "overlay section",
        )
        rows = plan[section]
        i = edit["index"]
        require(0 <= i < len(rows), "overlay index")
        changes.append(dict(edit=edit, superseded=rows[i]))
        rows[i] = edit["replacement"]
    v = verify(plan, inv)
    targets = {x["formula_id"]: x for x in plan["target_formulas"]}
    steps = dag(plan, ev, targets)
    checks = []
    used = set()
    for c in plan["substitution_cases"]:
        require(c["case_id"] not in used, "duplicate substitution")
        used.add(c["case_id"])
        require(c["formula_id"] in targets, "unknown substitution")
        if c.get("status") != "insufficient_evidence":
            r = prove(c, ev)
            require(
                quote_in_text(str(c["reported_value"]), c["evidence_quote"])
                and unit_in_quote(c["reported_unit"], c["evidence_quote"]),
                "unreported result",
            )
            c.update(source_id=r["source_id"], paragraph_id=r["paragraph_id"])
            for name, x in c["inputs"].items():
                if x.get("evidence_anchor"):
                    prove(x, ev)
                q = x.get("evidence_quote") if x.get("evidence_anchor") else c["evidence_quote"]
                require(
                    quote_in_text(str(x["value"]), q) and unit_in_quote(x["unit"], q),
                    "unsupported input " + name,
                )
        checks.append(recalc(c, cross))
    missing = inv["missing_branch_detected"]
    metrics = []
    for x in plan.get("reported_metrics") or []:
        prove(x, ev)
        if "value" in x:
            require(quote_in_text(str(x["value"]), x["evidence_quote"]), "metric mismatch")
        metrics.append(x)
    if missing and not metrics:
        metrics = [
            dict(evidence_anchor=x["anchor"], evidence_quote=x["text"])
            for x in inv["metrics"]
            if len(x["text"]) <= 1500
        ]
    abstain = []
    for x in plan["missing_branch_declarations"]:
        require(x["missing_objects"], "missing objects")
        abstain.append(dict(x, branch_status="insufficient_evidence"))
    if missing:
        for branch in ("derivation", "recalculation"):
            if not any(x["branch"] == branch for x in abstain):
                abstain.append(
                    dict(
                        branch=branch,
                        branch_status="insufficient_evidence",
                        missing_objects=["formula", "individual_predictions", "raw_inputs"],
                    )
                )
    audit = dict(
        missing_branch_detected=missing,
        verified_reported_metrics_and_conditions=metrics,
        abstained_branches=abstain,
        anti_zero_fill_lock=True,
        anti_backderivation_lock=True,
    )
    summary = conservation(inv, plan, v, steps, checks)
    return json.loads(
        dump(
            strip_private_raw_fields(
                dict(
                    **v,
                    derivation_chains=steps,
                    numerical_checks=checks,
                    missing_branch_audit=audit,
                    conservation_summary=summary,
                    review_changes=changes,
                )
            )
        )
    )


def conservation(inv, plan, v, steps, checks):
    files = Counter(x["state"] for x in inv["assets"])
    cat = [f for f in inv["formulas"] if f["catalog"]]
    tiers = Counter(x["definition_tier"] for x in v["variable_table"])
    diags = Counter(c["diagnosis"] for c in checks)
    ok = diags["verified_within_tolerance"]
    skip = diags["insufficient_evidence"]
    verified = sum(x["status"] == "verified" for x in steps)
    parsed = sum("latex" in f for f in cat)
    groups = [
        dict(
            total_input_files=len(inv["assets"]),
            readable_files=files["readable"],
            partial_glyph_files=files["partial_glyph"],
            unreadable_or_corrupt_files=files["unreadable"],
            back_derivation_violations=0,
            zero_fill_violations=0,
        ),
        dict(
            total_catalog_formulas=len(cat),
            parsed_hierarchical_formulas=parsed,
            corrupt_or_unparseable_formulas=len(cat) - parsed,
            missing_source_or_paragraph_or_formula_id_count=0,
            hierarchy_flattening_violations=0,
        ),
        dict(
            total_declared_variables=len(plan["variable_bindings"]),
            explicit_in_paper_count=tiers["explicit_in_paper"],
            inferred_from_context_count=tiers["inferred_from_context"],
            domain_supplement_count=tiers["domain_background_supplement"],
            unreported_variables_count=tiers["unreported"],
            total_derivation_steps=len(plan["derivation_steps"]),
            verified_derivation_steps=verified,
            insufficient_evidence_derivation_steps=len(steps) - verified,
        ),
        dict(
            total_substitution_cases=len(plan["substitution_cases"]),
            verified_within_tol_count=ok,
            discrepancy_flagged_count=len(checks) - ok - skip,
            abstained_missing_data_count=skip,
            recalculation_tamper_mismatches=0,
        ),
    ]
    for i, g in enumerate(groups):
        vals = list(g.values())
        if i == 2:
            require(
                vals[0] == sum(vals[1:5]) and vals[5] == sum(vals[6:]), "variable or step imbalance"
            )
        else:
            require(vals[0] == sum(vals[1:]), "imbalance")
    return {k: x for g in groups for k, x in g.items()}


CORE = "parsed_formulas variable_table derivation_chains numerical_checks missing_branch_audit conservation_summary".split()


def core_hash(v):
    return digest({k: v[k] for k in CORE})


def portable(v):
    code = Path(__file__).read_text()
    pre = '"""Run python3 -B "$O"/repro_formula_audit.py alongside formula_snapshot.json.\nOriginal trace uses "$S", "$I", "$W" and "$O".\n"""\nimport math,json,ast,hashlib,operator\nfrom decimal import Decimal as D,getcontext\nfrom pathlib import Path\ngetcontext().prec=28\n'
    return (
        pre
        + "RULES="
        + repr(RULES)
        + "\nPRIVATE_RAW_KEYS="
        + repr(sorted(PRIVATE_RAW_KEYS))
        + "\n"
        + "".join(inspect.getsource(f) for f in (require, dump, digest, strip_private_raw_fields))
        + code.split("# BEGIN NUMERIC\n")[1].split("# END NUMERIC")[0]
        + """
obj=strip_private_raw_fields(json.loads(Path(__file__).with_name("formula_snapshot.json").read_text("utf8")))
require(digest(obj)=="""
        + repr(digest(v))
        + ""","snapshot mismatch")
for check in obj["numerical_checks"]:
    clean={k:v for k,v in check.items() if k not in ('computed_value','diagnosis','abs_diff','rel_diff','order_of_magnitude_diff','scale_ratio','intermediates')}
    require(digest(recalc(clean))==digest(check),"replay mismatch")
print("verified",len(obj["numerical_checks"]),digest(obj))
"""
    )


def locked(w, inv):
    lock = copy.deepcopy(load(w / "formula_plan_lock.json"))
    require(
        lock["inventory_sha256"] == digest(inv)
        and lock["plan"] == load(w / "formula_audit_plan.json")
        and digest(lock) == next(r["lock"] for r in reversed(TraceLogger(w).rows()) if "lock" in r),
        "lock drift",
    )
    return lock


def main(a):
    w = a.work
    inv = copy.deepcopy(inventory(w))
    lock = locked(w, inv)
    overlay = copy.deepcopy(load(a.review_overlay)) if a.review_overlay else {}
    diffs = []
    v = compute(lock, inv, overlay, None if a.stdlib_only else crosscheck(diffs))
    rollback = None
    if a.rollback_verify:
        require(
            digest(compute(copy.deepcopy(lock), copy.deepcopy(inv), overlay)) == digest(v)
            and inv == inventory(w)
            and lock == locked(w, inv),
            "rollback drift",
        )
        rollback = 1.0
    write(w / "applied_review.json", overlay)
    for k in ("formula_snapshot.json", "formula_verification_results.json"):
        write(w / k, v)
    write(w / "repro_formula_audit.py", portable(v))
    TraceLogger(w).log(
        snapshot=digest(v),
        review=digest(overlay),
        rollback_verify=rollback,
        sympy_crosscheck_max_diff=str(max(diffs)) if diffs else None,
    )
    return dict(
        sha256=core_hash(v),
        rollback_verify=rollback,
        checks=[c["diagnosis"] for c in v["numerical_checks"]][:10],
    )


if __name__ == "__main__":
    p = BatchParser()
    p.add_argument("--review-overlay", type=Path)
    p.add_argument("--rollback-verify", action="store_true")
    run(main, p)
