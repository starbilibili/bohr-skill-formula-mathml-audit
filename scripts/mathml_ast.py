"""Lossless presentation tree plus a readable projection. Never evaluate XML."""

from common import *
from html.entities import html5


def local_tag(e):
    return e.tag.split("}")[-1]


def tag(e):
    return local_tag(e).lower()


def visible(e):
    return "".join(e.itertext()).strip()


REFS = {"ref-list", "referencelist", "bibliography", "references", "listbibl", "ref"}
WRAPPERS = {
    "disp-formula",
    "inline-formula",
    "formula",
    "formula-node",
    "equation",
    "inline-equation",
    "display-formula",
}
OPS = dict(
    zip(
        "∑∏∫∮∞→↔≤≥≠≈±×·⋅∂∇ℏ‡†∈∉∝∀∃∧∨⊂⊆∪∩∅…⋯⊗∓⇒",
        r"\sum \prod \int \oint \infty \to \leftrightarrow \le \ge \ne \approx \pm \times \cdot \cdot \partial \nabla \hbar \ddagger \dagger \in \notin \propto \forall \exists \land \lor \subset \subseteq \cup \cap \emptyset \ldots \cdots \otimes \mp \Rightarrow".split(),
    )
)
OPS.update(RULES["greek_unicode_map"])
OPS.update(
    {"−": "-", "⁢": r"\,", "⁣": ",", "⁡": "", "lim": r"\lim", "{": r"\{", "}": r"\}", "‖": r"\Vert"}
)


def symbol(t):
    if t in OPS:
        return OPS[t]
    return join([OPS.get(c, "\\" + c if c in "%$&#_" else c) for c in t])


def join(parts):
    s = ""
    for p in parts:
        if re.search(r"\\[a-zA-Z]+\Z", s) and re.match("[a-zA-Z]", p):
            s += " "
        s += p
    return s


def group(s):
    return "{" + s + "}"


def base(s):
    return s if re.fullmatch(r".|\\[a-zA-Z]+(?:\{[^{}]*\})?", s) else group(s)


def tree(e):
    return dict(
        tag=local_tag(e),
        attributes=e.attrib,
        text=e.text or "",
        children=[dict(tree(c), tail=c.tail or "") for c in e],
    )


def render(e):
    t = tag(e)
    a = [render(c) for c in e]
    s = join([(e.text or "").strip()] + [x + (c.tail or "").strip() for x, c in zip(a, e)])
    if t in ("mi", "mo", "mn", "ms"):
        s = symbol(s)
    if t == "mtext":
        s = r"\text" + group(re.sub(r"([%$#&_{}])", r"\\\1", s))
    if t == "semantics":
        s = a[0]
    if t == "mspace":
        s = r"\,"
    if t in ("annotation", "annotation-xml", "none", "mprescripts"):
        s = ""
    if t == "mfrac":
        x, y = a
        s = (
            (r"\binom" if re.fullmatch(r"0(?:px|pt|em)?", e.get("linethickness", "")) else r"\frac")
            + group(x)
            + group(y)
        )
    if t == "msqrt":
        s = r"\sqrt" + group(s)
    if t == "mroot":
        x, y = a
        s = r"\sqrt[" + y + "]" + group(x)
    if t in ("msub", "msup", "msubsup", "mover", "munder", "munderover"):
        require(len(a) == (3 if t in ("msubsup", "munderover") else 2), "arity")
        acc = RULES["accent_map"].get(visible(e[1]))
        if t == "mover" and acc:
            s = "\\" + acc + group(a[0])
        else:
            s = base(a[0])
            if t not in ("msup", "mover"):
                s += "_" + group(a[1])
            if t not in ("msub", "munder"):
                s += "^" + group(a[-1])
    if t == "mmultiscripts":
        i = next((i for i, c in enumerate(e) if tag(c) == "mprescripts"), len(a))

        def pairs(xs):
            require(len(xs) % 2 == 0, "script pairs")
            return "{}".join("_" + group(x) + "^" + group(y) for x, y in zip(xs[::2], xs[1::2]))

        s = ("{}" + pairs(a[i + 1 :]) if i < len(a) else "") + base(a[0]) + pairs(a[1:i])
    if t in ("mtr", "mlabeledtr"):
        s = " & ".join(a)
    if t == "mtable":
        s = r"\begin{aligned}" + r" \\ ".join(a) + r"\end{aligned}"
    if t == "mfenced":
        l, r, sep = [
            e.get(k, d) for k, d in zip(("open", "close", "separators"), RULES["fence_defaults"])
        ]
        env = {"[": "bmatrix", "(": "pmatrix", "|": "vmatrix", "‖": "Vmatrix", "{": "cases"}.get(l)
        if (
            env
            and len(a) == 1
            and tag(e[0]) == "mtable"
            and r == {"[": "]", "(": ")", "{": ""}.get(l, l)
        ):
            s = a[0].replace("{aligned}", group(env), 1)
            s = s[:-9] + group(env)
        else:
            sep = sep.strip()
            s = (
                r"\left"
                + (symbol(l) or ".")
                + "".join(
                    (symbol(sep[min(i - 1, len(sep) - 1)]) if sep and i else "") + x
                    for i, x in enumerate(a)
                )
                + r"\right"
                + (symbol(r) or ".")
            )
    if t == "mphantom":
        s = r"\phantom" + group(s)
    if e.get("mathvariant") == "bold":
        s = r"\mathbf" + group(s)
    return s


def structure_signature(e):
    tags = Counter(tag(x) for x in e.iter())

    def depth(x):
        return 1 + max((depth(y) for y in x), default=0)

    return {
        **{k + "_count": tags[t] for t, k in RULES["mathml_elements"].items()},
        "max_nesting_depth": depth(e),
        "greek_tokens": [c for c in visible(e) if c in RULES["greek_unicode_map"]],
        "sub_sup_tokens": [
            visible(y)
            for x in e.iter()
            if tag(x) in ("msub", "msup", "msubsup")
            for y in list(x)[1:]
        ],
    }


mathml_structure_signature = structure_signature


def parse_xml(text):
    require("<!ENTITY" not in text.upper(), "entity declarations unsupported")

    def entity(m):
        k = m[1]
        if k in ("amp", "lt", "gt", "apos", "quot"):
            return m[0]
        return "".join("&#%s;" % ord(c) for c in html5[k + ";"])

    return ET.fromstring(re.sub(r"&([A-Za-z][\w.]+);", entity, text))


def meta(e, *names):
    keys = [x.replace("-", "_").lower() for x in names]
    attrs = {k.split("}")[-1].replace("-", "_").lower(): v for k, v in e.attrib.items()}
    for k in keys:
        if attrs.get(k):
            return attrs[k]
        for c in e:
            if tag(c).replace("-", "_") == k and visible(c):
                return visible(c)
    return ""


def comparison_tex(tex):
    """Normalize presentation only. Preserve grouped expressions and script direction."""
    tex = re.sub(r"\\(?:left|right)(?![a-zA-Z])", "", tex)
    tex = re.sub(r"\\mathrm(?=\s*\{)", r"\\text", tex)
    tex = re.sub(r"\s+", "", tex)
    tex = re.sub(r"\{([A-Za-z]+)\}(?=[_^])", r"\1", tex)
    return re.sub(r"([_^])\{([a-zA-Z0-9])\}", r"\1\2", tex)



STD_TEX_MACROS = {
    r"\dd": "d",
    r"\bm": r"\mathbf",
    r"\vec": r"\overrightarrow",
    r"\dfrac": r"\frac",
    r"\tfrac": r"\frac",
}


def parse_tex_macros(text):
    macros = dict(STD_TEX_MACROS)
    for m in re.finditer(r"\\(?:newcommand|renewcommand|def)\s*\{?(\\[A-Za-z]+)\}?\s*(?:\[0\])?\s*\{([^{}]{1,120})\}", text):
        macros[m[1]] = m[2].strip()
    return macros


def expand_latex_macros(tex, macros=None):
    out = tex.strip()
    table = dict(STD_TEX_MACROS, **(macros or {}))
    for k, v in sorted(table.items(), key=lambda kv: -len(kv[0])):
        out = re.sub(re.escape(k) + r"(?![A-Za-z])", lambda _: v, out)
    return out


def latex_structure_signature(tex):
    def depth_of(s):
        d = m = 0
        for ch in s:
            if ch == "{":
                d += 1
                m = max(m, d)
            elif ch == "}":
                d = max(0, d - 1)
        return max(1, m + 1)

    greek_map = {v: k for k, v in RULES["greek_unicode_map"].items() if v.startswith("\\")}
    greeks = [greek_map[m] for m in re.findall(r"\\[A-Za-z]+", tex) if m in greek_map]
    greeks += [c for c in tex if c in RULES["greek_unicode_map"]]
    sub_sup = re.findall(r"[_^](?:\{([^{}]+)\}|([A-Za-z0-9]))", tex)
    return {
        "frac_count": len(re.findall(r"\\[dt]?frac\b", tex)),
        "sub_count": tex.count("_"),
        "sup_count": tex.count("^"),
        "msubsup_count": len(re.findall(r"_[^{}\s]+\^[^{}\s]+|_\{[^{}]+\}\^\{[^{}]+\}", tex)),
        "sqrt_count": len(re.findall(r"\\sqrt\b(?!\[)", tex)),
        "root_count": len(re.findall(r"\\sqrt\[", tex)),
        "munderover_count": len(re.findall(r"\\(?:sum|int|oint|prod)\b", tex)),
        "under_count": len(re.findall(r"\\(?:underset|lim_)\b", tex)),
        "over_count": len(re.findall(r"\\(?:overset|hat|bar|overline|tilde|vec|dot|ddot)\b", tex)),
        "mfenced_count": len(re.findall(r"\\left\b", tex)),
        "mtable_count": len(re.findall(r"\\begin\{(?:aligned|matrix|bmatrix|pmatrix|vmatrix|cases|array)\}", tex)),
        "multiscripts_count": 0,
        "max_nesting_depth": depth_of(tex),
        "greek_tokens": greeks,
        "sub_sup_tokens": [a or b for a, b in sub_sup],
    }


def extract_latex(text, doc_id, chunks=None, catalog=False):
    macros = parse_tex_macros(text)
    cleaned = re.sub(r"(?is)\b(?:references|bibliography|参考文献)\b.*", "", text)
    pat = re.compile(
        r"(?s)\\begin\{(equation\*?|align\*?|gather\*?)\}(.*?)\\end\{\1\}"
        r"|\$\$(.+?)\$\$"
        r"|\\\[(.+?)\\\]"
    )
    forms = []
    chunk_rows = chunks or []
    for idx, m in enumerate(pat.finditer(cleaned), 1):
        raw = (m[2] if m[1] else (m[3] if m[3] is not None else m[4])).strip()
        if not raw or len(raw) > 2000:
            continue
        lbl = re.search(r"\\label\{([^}]+)\}", raw)
        fid = lbl[1] if lbl else f"L{idx:03}"
        body = re.sub(r"\\label\{[^}]+\}", "", raw).strip()
        latex = expand_latex_macros(body, macros)
        if not latex:
            continue
        pid = "P001"
        src = doc_id
        if chunk_rows:
            pre = cleaned[: m.start()].splitlines()
            tail_line = pre[-1].strip() if pre else ""
            for ch in chunk_rows:
                if body[:30] in ch["text"] or (tail_line and tail_line[:30] in ch["text"]):
                    pid = ch["paragraph_id"]
                    src = ch["source_id"]
                    break
            else:
                pid = chunk_rows[0]["paragraph_id"]
                src = chunk_rows[0]["source_id"]
        forms.append(
            dict(
                source_id=src,
                paragraph_id=pid,
                sec_id="",
                formula_id=fid,
                doc_id=doc_id,
                label=fid,
                catalog=catalog,
                representation="latex_source",
                ast={"tag": "latex", "attributes": {}, "text": latex, "children": []},
                tex_math=body,
                latex=latex,
                structure_signature=latex_structure_signature(latex),
                tex_comparison="latex_source",
            )
        )
    return forms


def extract_xml(text, doc_id, catalog=False):
    root = parse_xml(text)
    for e in root.iter():
        for c in list(e):
            if tag(c) in REFS:
                pos = list(e).index(c)
                parent = e[pos - 1] if pos else e
                key = "tail" if pos else "text"
                setattr(parent, key, (getattr(parent, key) or "") + (c.tail or ""))
                e.remove(c)
    chunks = []
    formulas = []

    def visit(e, src, pid="", sec="", wrap=None):
        t = tag(e)
        if t in ("article", "pubmedarticle", "document", "book-part", "source"):
            src = meta(e, "source_id", "id") or next(
                (visible(c) for c in e.iter() if tag(c) in ("pmid", "article-id")), src
            )
        src = meta(e, "source_id", "sourceid") or src
        if t in ("sec", "section", "app"):
            sec = meta(e, "id", "sec_id") or sec
        pid = meta(e, "paragraph_id", "para_id", "paragraphid") or pid
        if t in (
            "p",
            "para",
            "paragraph",
            "abstracttext",
            "articletitle",
            "title",
            "caption",
            "td",
            "abstract",
            "simple-para",
            "text",
            "statement",
            "entry",
            "table-wrap",
            "table",
            "description",
            "body-text",
        ):
            pid = meta(e, "paragraph_id", "para_id", "paragraphid", "id") or f"P{len(chunks) + 1:03}"
            if not catalog and visible(e):
                chunks.append(dict(source_id=src, paragraph_id=pid, sec_id=sec, text=visible(e)))
        if t in WRAPPERS:
            if wrap is None or meta(e, "formula_id", "id"):
                wrap = e
        if t == "math" or (
            t in WRAPPERS and not any(tag(x) in WRAPPERS | {"math"} for x in list(e.iter())[1:])
        ):
            u = e if wrap is None else wrap
            fid = (
                meta(e, "formula_id", "formulaid")
                or meta(u, "formula_id", "formulaid", "id", "source_ref", "rid")
                or meta(e, "id")
                or f"F{len(formulas) + 1:03}"
            )
            pid = pid or f"P{len(chunks) + 1:03}"
            tex = next((visible(c) for c in u.iter() if tag(c) == "tex-math"), "")
            row = dict(
                source_id=src,
                paragraph_id=pid,
                sec_id=sec,
                formula_id=fid,
                doc_id=doc_id,
                label=meta(u, "label"),
                catalog=catalog,
                ast=tree(e),
                tex_math=tex,
            )
            try:
                if t != "math" and tex:
                    latex = expand_latex_macros(tex)
                    require(latex, "empty math")
                    row.update(
                        latex=latex,
                        representation="tex_only",
                        structure_signature=latex_structure_signature(latex),
                        tex_comparison="tex_only",
                    )
                else:
                    require(t == "math", "no MathML")
                    latex = render(e)
                    require(latex, "empty math")
                    row.update(
                        latex=latex,
                        structure_signature=structure_signature(e),
                        tex_comparison=(
                            "match" if comparison_tex(tex) == comparison_tex(latex) else "review"
                        )
                        if tex
                        else "absent",
                    )
            except (ValueError, IndexError):
                row["issue"] = "unparseable_formula"
            formulas.append(row)
            if not catalog and not any(
                x["paragraph_id"] == pid and x["source_id"] == src for x in chunks
            ):
                chunks.append(
                    dict(source_id=src, paragraph_id=pid, sec_id=sec, text=row.get("latex", tex))
                )
            return
        for c in e:
            visit(c, src, pid, sec, wrap)

    visit(root, meta(root, "source_id", "id") or doc_id)
    if not chunks and not catalog and visible(root):
        chunks.append(dict(source_id=doc_id, paragraph_id="P001", text=visible(root)))
    return chunks, formulas
