from contract_compiler import *
from contract_compiler import _packed_utf8_bytes
from formula_corpus_inventory import files, fingerprint
from formula_reconciler import verify_formula_numbers
from mathml_and_symbol_verifier import locks


def refresh_brief(a, inv, candidate, ctx, state, errors):
    w, o = a.work, a.output
    try:
        v = ctx.get(SNAP) or load(w / "formula_snapshot.json")
        snippet = ctx.get("snippet") or load(w / "reconciled_formula_audit.json")["snippet"]
        full = candidate["full"]
        s = render_brief(
            inv, v, state, full["uncertainty"], full["limitations"], snippet, errors
        )
        if not brief_fits(s) or overclaim_scan(s) or verify_formula_numbers(s, dict(inv, **v)):
            raise ValueError("brief content gate failed")
        if (candidate["partial_required"] or errors) and overclaim_scan(s, r"\bcomplete(?:d)?\b|全部完成"):
            raise ValueError("brief status drift")
        locks(s, inv["missing_branch_detected"])
        write(o / BRIEF, s)
    except Exception:
        snippet_line = "审计状态：" + state
        try:
            snippet_line = (ctx.get("snippet") or load(w / "reconciled_formula_audit.json")["snippet"]).splitlines()[0]
        except Exception:
            pass
        gaps = [f"blocking gates: {len(errors)} (see gate_report.json)"] if errors else []
        s = compile_final_reply_brief(
            status=state,
            deliverables=DELIVERABLES,
            findings=[snippet_line],
            warnings_or_gaps=gaps,
            max_chars=1200,
            max_tokens=320,
        )
        if brief_fits(s):
            write(o / BRIEF, s)


def main(a):
    w, o = a.work, a.output
    path = o / "result.json"
    inv = inventory(w)
    candidate = load(w / "candidate.json")
    schema, _ = contract(inv["case"])
    result = candidate["result"]
    log = TraceLogger(w).rows()
    mark = next(x for x in reversed(log) if "candidate" in x)
    prev = w / "gate_report.json"
    old = load(prev) if prev.exists() else {}
    errors = []
    gates = {}
    ctx = {}

    def g1():
        require(mark["candidate"] == digest(candidate), "candidate modified")
        require(
            sha(path)
            in (
                mark["pending"],
                digest((dump(result) + "\n").encode()),
                old.get("downgrade_sha256"),
            ),
            "result modified",
        )
        require(
            path.stat().st_size <= RESULT_BYTE_LIMIT and _packed_utf8_bytes(result) <= RESULT_BYTE_LIMIT,
            "result exceeds 72000 B",
        )
        require(
            {p.relative_to(a.input).as_posix(): fingerprint(p) for p in files(a.input)}
            == {x["relative"]: x["sha256"] for x in inv["assets"]},
            "input changed",
        )
        problems = validate_against_contract(result, schema)
        require(not problems, problems[:6])

    def g2():
        r = reconcile(w)
        require(
            r == load(w / "reconciled_formula_audit.json")
            and digest(r) == next(x["reconciled"] for x in reversed(log) if "reconciled" in x),
            "reconciliation drift",
        )
        c, art = build(inv, r, candidate["append"], candidate["projection"])
        require(c == candidate, "projection drift")
        ctx.update(art)
        ctx["snippet"] = r["snippet"]

    def g3():
        require(
            load(o / SNAP) == ctx[SNAP]
            and core_hash(ctx[SNAP]) == candidate["full"]["core_sha256"],
            "snapshot drift",
        )
        if INDEX_FULL_REL in ctx or (o / INDEX_FULL_REL).is_file():
            require(
                INDEX_FULL_REL in ctx and load(o / INDEX_FULL_REL) == ctx[INDEX_FULL_REL],
                "index snapshot drift",
            )

    def g4():
        for k in (MATRIX, AUDIT):
            require(readable(o / k).read_bytes() == ctx[k].encode(), k + " drift")

    def g5():
        require(readable(o / REPRO).read_text() == ctx[REPRO], "replay script modified")
        proc = subprocess.run(
            [sys.executable, "-I", "-B", o / REPRO], capture_output=True, timeout=60
        )
        require(
            proc.returncode == 0 and digest(ctx[SNAP]).encode() in proc.stdout, "replay mismatch"
        )

    def g6():
        require(readable(o / REPORT).read_text() == ctx[REPORT], "report drift")

    def g7():
        rows = load(o / TRACE)
        require(
            rows == log[: len(rows)]
            and rows[-1] == mark
            and all('"$S"' in x["replay_cmd"] and '"$W"' in x["replay_cmd"] for x in rows),
            "trace prefix",
        )
        require(
            not any(str(p) in dump(rows) for p in [a.input, a.output, w, ROOT]), "trace privacy"
        )

    def g8():
        s = readable(o / BRIEF).read_text()
        require(brief_fits(s), "brief budget")
        locks(s, inv["missing_branch_detected"])
        if candidate["partial_required"]:
            require(not overclaim_scan(s, r"\bcomplete(?:d)?\b|全部完成"), "partial_required")
        require(
            not overclaim_scan(s) and not verify_formula_numbers(s, dict(inv, **ctx[SNAP])),
            "brief claims",
        )

    for i, test in enumerate((g1, g2, g3, g4, g5, g6, g7, g8), 1):
        try:
            test()
            gates[str(i)] = "pass"
        except Exception as e:
            gates[str(i)] = "fail"
            errors.append(f"Gate {i} {str(e)[:250]}")
    failures = (
        1 + old.get("failures", 0)
        if errors and old.get("candidate") == digest(candidate)
        else int(bool(errors))
    )
    if failures >= 2:
        errors.append("circuit_breaker_max_retries")
    state = "partial" if errors or candidate["partial_required"] else "complete"
    if digest(candidate) != mark["candidate"]:
        try:
            restored, _ = build(inv, reconcile(w), True, {})
            result = restored["result"]
        except Exception:
            result = load(path)
    out_obj = bounded_downgrade(result, schema, errors) if errors else result
    require(len((dump(out_obj) + "\n").encode("utf-8")) <= RESULT_BYTE_LIMIT, "final result exceeds 72000 B")
    write(path, out_obj)
    report = dict(
        gates=gates,
        blocking_issues=errors,
        status=state,
        candidate=digest(candidate),
        failures=failures,
        downgrade_sha256=sha(path) if errors else None,
    )
    write(prev, report)
    refresh_brief(a, inv, candidate, ctx, state, errors)
    required = sorted(
        {k for group in schema_choices(schema, schema) for s in group for k in as_list(s.get("required"))}
    )
    final = load(path)
    write(
        w / "partial_diagnostics.json",
        dict(
            status=state,
            stage="audited",
            gates=gates,
            blocking_issues=errors,
            uncomputed_required_fields=[k for k in required if k not in final],
            next_cmd=""
            if not errors
            else 'python3 -B "$S/scripts/skill_runner.py" audit --work "$W"',
        ),
    )
    if errors:
        print(dump(errors)[:480], file=sys.stderr)
        sys.exit(2)
    return dict(status=state, gates=len(gates), sha256=candidate["full"]["core_sha256"])


if __name__ == "__main__":
    run(main)
