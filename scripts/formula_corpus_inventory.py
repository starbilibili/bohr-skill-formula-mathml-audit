from common import *
from harness_core.bootstrap_skeleton import bootstrap_outputs
from mathml_ast import extract_xml, extract_latex


def role(p):
    if p.name.lower() in ("case.json", "task.md"):
        return "control_meta"
    if p.stem.lower() == "source-formulas":
        return "catalog"
    if p.stem.lower() == "publisher-source":
        return "publisher"
    if p.suffix.lower() in ".xml .pdf .docx .tex .html .htm".split():
        return "paper"
    if re.search("scale|policy|rubric|checklist", p.stem, re.I):
        return "control_meta"
    return "material"


def paragraph_chunks(pages, doc, ext):
    rows = []
    refs = False
    for page, body in enumerate(pages, 1):
        block = []

        def flush():
            if block:
                rows.append(
                    dict(
                        source_id=doc,
                        page=page,
                        paragraph_id=f"P{len(rows) + 1:03}",
                        text="\n".join(block),
                    )
                )
                block.clear()

        if ext in (".json", ".jsonl", ".yaml", ".yml"):
            block.append(body)
            flush()
            continue
        for line in body.splitlines():
            title = line.strip().strip("# ").rstrip()
            if re.fullmatch(r"(?:\d+[. ]*)?(references|bibliography|参考文献)[:：]?", title, re.I):
                flush()
                refs = True
            if refs and BODY_HEADING.fullmatch(title) and leaves_references(title, line):
                refs = False
            if refs:
                continue
            if not line.strip() or BODY_HEADING.fullmatch(title) or ext in (".csv", ".tsv"):
                flush()
            if line.strip():
                block.append(line)
        flush()
    return rows


def bridge(rows, cross):
    for x, y in zip(rows, rows[1:]):
        if x["source_id"] == y["source_id"] and (x.get("page") != y.get("page")) == cross:
            yield dict(
                x,
                paragraph_id=x["paragraph_id"] + "~" + y["paragraph_id"],
                text=x["text"] + ("\f" if cross else "\n") + y["text"],
            )


def same_page_chunks(rows):
    return list(bridge(rows, False))


def cross_page_chunks(rows):
    return list(bridge(rows, True))


def profile(rows):
    out = {}
    for i, k in enumerate(rows[0]):
        values = [str(r[i]) for r in rows[1:] if len(r) > i]
        scale = (
            "date" if values and all(re.match(r"\d{4}-\d\d-\d\d", x) for x in values) else "other"
        )
        out[str(k)] = dict(
            scale=scale,
            role="time_series"
            if scale == "date" or re.search("time|date|day|year|时间|日期", str(k), re.I)
            else "value",
            missing=sum(x in MISSING for x in values),
        )
    return out


MISSING = {"", "NA", "NULL", "N/A"}


def parse(p, a, stdlib):
    ext = p.suffix.lower()
    doc = a["doc_id"]
    tables = []
    pages = []
    issues = a["issues"]
    if ext == ".pdf":
        r = extract_pdf(p, stdlib)
        issues.extend(r["issues"])
        a["engine"] = r["extractor"]
        require(r["status"] == "ok", r["status"])
        pages = ["\n".join(ls) for _, ls in r["pages"]]
    elif ext == ".docx":
        with office(p) as z:
            pages = [
                "\n\n".join(
                    "".join(e.itertext())
                    for e in ET.fromstring(z.read("word/document.xml")).iterfind(".//{*}p")
                )
            ]
    elif ext in (".xlsx", ".db", ".sqlite", ".sqlite3"):
        tables = list((xlsx if ext == ".xlsx" else sqltables)(p))
        pages = ["\n\n".join(dump(r) for _, rows in tables for r in rows)]
    else:
        text, a["encoding"] = decode(p.read_bytes())
        require("\0" not in text, "unreadable")
        if ext in (".xml", ".nxml", ".mathml") or (
            a["role"] in ("publisher", "catalog") and text.lstrip().startswith("<")
        ):
            chunks, forms = extract_xml(text, doc, a["role"] == "catalog")
            return chunks, forms, tables
        if ext in (".html", ".htm"):
            text = html.unescape(
                re.sub("<[^>]+>", " ", re.sub(r"(?i)</(?:p|div|tr|section)>", "\n\n", text))
            )
        if ext in (".csv", ".tsv", ".txt", ".dat"):
            body = "\n".join(
                x for x in text.splitlines() if x.strip() and not x.lstrip().startswith(("#", "%"))
            )
            try:
                sep = csv.Sniffer().sniff(body[:4096], delimiters=",;\t|").delimiter
            except csv.Error:
                sep = None
            rows = (
                list(csv.reader(io.StringIO(body), delimiter=sep))
                if sep
                else [r.split() for r in body.splitlines()]
            )
            if (
                rows
                and len(rows[0]) > 1
                and (ext in (".csv", ".tsv") or len({len(r) for r in rows}) == 1)
            ):
                tables = [("data", rows)]
        if ext == ".md":
            for m in re.finditer(
                r"(?m)^[^\n]*\|[^\n]*\n[ |:-]*---[ |:-]*\n(?:[^\n]*\|[^\n]*(?:\n|$))+",
                re.sub(r"(?s)\x60{3}.*?\x60{3}", "", text),
            ):
                tables.append(
                    (
                        "markdown",
                        [
                            r.strip("| ").split("|")
                            for i, r in enumerate(m[0].splitlines())
                            if i != 1
                        ],
                    )
                )
        if ext in (".json", ".jsonl"):
            obj = (
                json.loads(text)
                if ext == ".json"
                else [json.loads(x) for x in text.splitlines() if x.strip()]
            )
            for k, rs in obj.items() if isinstance(obj, dict) else [("data", obj)]:
                if isinstance(rs, list) and rs and all(isinstance(r, dict) for r in rs):
                    keys = list(dict.fromkeys(x for r in rs for x in r))
                    tables.append((k, [keys] + [[r.get(x) for x in keys] for r in rs]))
            a["records"] = obj
            if isinstance(obj, dict) and obj.get("isWithdrawn") is True:
                issues.append("withdrawn")
        if ext in (".bib", ".ris"):
            a["records"] = list(bib_entries(text, issues) if ext == ".bib" else ris_entries(text))
            if not a["records"] or ext == ".ris" and not re.search(r"(?m)^ER\s*-", text):
                issues.append("corrupt_reference")
            return [], [], tables
        pages = text.split("\f")
    chunks = paragraph_chunks(pages, doc, ext)
    forms = []
    if ext in (".tex", ".md", ".txt") and a["role"] in ("paper", "publisher", "material"):
        forms = extract_latex("\f".join(pages), doc, chunks, a["role"] == "catalog")
    return chunks, forms, tables


def files(root):
    return sorted(
        p for p in root.rglob("*") if (p.is_symlink() or p.is_file()) and p.name != ".DS_Store"
    )


def fingerprint(p):
    try:
        return sha(p)
    except (OSError, ValueError):
        return None


def scan(a):
    w, o = a.work, a.output
    assets = []
    chunks = []
    forms = []
    tables = []
    case = {}
    workflows = []
    for i, p in enumerate(files(a.input), 1):
        d = f"D{i:03}"
        asset = dict(
            doc_id=d,
            relative=p.relative_to(a.input).as_posix(),
            sha256=fingerprint(p),
            role=role(p),
            issues=[],
            state="readable",
        )
        assets.append(asset)
        try:
            readable(p)
            if role(p) == "control_meta":
                s = decode(p.read_bytes())[0]
                if p.name == "case.json":
                    case = as_dict(json.loads(s))
                elif p.name == "task.md":
                    for body in re.findall(r"(?is)\x60{3}json\s*(.*?)\x60{3}", s):
                        try:
                            workflows.append(json.loads(body))
                        except ValueError:
                            asset["issues"].append("invalid_task_fence")
                continue
            rows, fs, ts = parse(p, asset, a.stdlib_only)
            if "partial_glyph_loss" in asset["issues"] or "empty_pdf_page" in asset["issues"]:
                asset["state"] = "partial_glyph"
            for row in rows + same_page_chunks(rows) + cross_page_chunks(rows):
                row.update(doc_id=d, anchor=d + ":" + row["source_id"] + ":" + row["paragraph_id"])
                chunks.append(row)
            forms.extend(fs)
            for name, m in ts:
                if m:
                    tables.append(
                        dict(
                            doc_id=d,
                            table_id=f"T{len(tables) + 1:02}",
                            name=name,
                            rows=m,
                            columns=profile(m),
                            row_count=len(m) - 1,
                        )
                    )
        except Exception as e:
            asset.update(
                state="unreadable",
                issues=asset["issues"] + [type(e).__name__ if str(p) in str(e) else str(e)[:160]],
            )
    metrics = [
        r
        for r in chunks
        if "~" not in r["paragraph_id"] and re.search(r"\d|condition|条件", r["text"], re.I)
    ]
    absent = any(
        case.get(k) is False
        for k in (
            "has_formula_representation",
            "has_raw_data",
            "has_individual_predictions",
            "raw_data_available",
            "formula_available",
            "predictions_available",
        )
    )
    inv = dict(
        case=case,
        case_id=case.get("case_id") or "unreported",
        input=str(a.input),
        output=str(o),
        assets=assets,
        paragraph_chunks=chunks,
        formulas=forms,
        tables=tables,
        metrics=metrics,
        workflows=workflows,
        missing_branch_detected=absent
        or not any(f.get("latex") and not f["catalog"] for f in forms)
        or bool(case.get("missing_branch_detected")),
        extracted_formula_count=sum(bool(f.get("latex")) and not f["catalog"] for f in forms),
    )
    return inv


def contract_partial(raw, schema):
    obj = dict(raw)
    for key, value in list(obj.items()):
        specs = list(property_specs(schema, key))
        if not specs or not any(validate_against_contract(value, s, root=schema) for s in specs):
            continue
        if isinstance(value, (dict, list)) and all(
            not validate_against_contract(dump(value), s, root=schema) for s in specs
        ):
            obj[key] = dump(value)
    required = {
        k
        for group in schema_choices(schema, schema)
        for s in group
        for k in as_list(s.get("required"))
    }
    for key in sorted(required - set(obj)):
        specs = list(property_specs(schema, key))
        spec = {"allOf": specs} if len(specs) > 1 else (specs[0] if specs else True)
        obj[key] = build_schema_placeholder(spec, schema)
    return prune_closed(with_status(obj, schema, False), schema, schema)


def main(a):
    w = a.work
    inv = scan(a)
    write(w / "formula_inventory.json", inv)
    write(w / "raw_formulas_index.json", inv["formulas"])
    write(w / "paragraph_chunks.json", inv["paragraph_chunks"])

    summary = {
        k: len(inv[k]) for k in ("assets", "formulas", "tables", "metrics", "paragraph_chunks")
    }
    summary["missing_branch_detected"] = inv["missing_branch_detected"]
    write(
        w / "corpus_digest.md",
        dump(summary)
        + "\n"
        + "\n".join(
            dump(r)
            for r in inv["assets"][:20]
            for r in [{k: v for k, v in r.items() if k != "records"}]
        ),
    )
    schema, _ = contract(inv["case"])
    raw = dict(
        case_id=inv["case_id"],
        status="partial",
        summary=summary,
        sources=strip_private_raw_fields(
            [{k: v for k, v in x.items() if k != "records"} for x in inv["assets"]]
        ),
        uncertainty=["inventory only"],
        change_records=["input indexed"],
        parsed_formulas=[{k: v for k, v in f.items() if k != "ast"} for f in inv["formulas"]],
        reported_candidates=inv["metrics"][:12],
    )
    result = contract_partial(raw, schema)
    errors = validate_against_contract(result, schema)
    if errors:
        result = downgrade(result, schema, errors)
        errors = validate_against_contract(result, schema)
    if errors:
        bootstrap_outputs(
            w,
            a.output,
            dict(case_id=inv["case_id"], assets=inv["assets"], tables=inv["tables"]),
            schema,
            errors=errors,
            current_step="inventory",
            next_cmd="skill_runner.py plan --emit-skeleton",
        )
    else:
        write(a.output / "result.json", result)
    write(w / "tool_trace.json", [])
    TraceLogger(w).log(inventory=digest(inv))
    return summary


if __name__ == "__main__":
    run(main)
