from common import *
from harness_core import bounded_io


def main(a):
    inv = inventory(a.work)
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
    key = next((k for k in kinds if getattr(a, k)), None)
    rows = inv["formulas" if a.formula else kinds.get(key, "paragraph_chunks")]

    def filtered():
        for r in rows:
            x = as_dict(r)
            if any(
                val and x.get(k) != val
                for k, val in [
                    ("doc_id", a.doc),
                    ("paragraph_id", a.para),
                    ("formula_id", a.formula),
                ]
            ):
                continue
            if a.faults and not x.get("issues"):
                continue
            if a.artifacts and "artifacts/" not in x["relative"]:
                continue
            if a.formulas or a.list:
                r = {
                    k: v for k, v in x.items() if k not in ("ast", "records", "structure_signature")
                }
            s = dump(r)
            if (
                a.search
                and a.search.lower() not in s.lower()
                or a.regex
                and not re.search(a.regex, s, re.I)
            ):
                continue
            yield s

    items = list(filtered())
    off = max(0, a.offset)
    if a.char_offset and off < len(items):
        items[off] = items[off][a.char_offset :]
    key = next((k for k in kinds if getattr(a, k)), None)
    flag = (" --" + key) if key else (" --formula " + a.formula if a.formula else "")
    res = bounded_io.paginate_items(
        items,
        offset=a.offset,
        limit=a.limit,
        max_chars=min(a.max_chars, 3200),
        cmd_prefix='python3 -B "$S/scripts/inspect_formula_corpus.py" --work "$W"' + flag,
    )
    print(res["rendered"])
    TraceLogger(a.work).log()


if __name__ == "__main__":
    p = BatchParser()
    for k in "list artifacts formulas tables metrics conditions faults workflows".split():
        p.add_argument("--" + k, action="store_true")
    for k in "formula doc para search regex".split():
        p.add_argument("--" + k)
    for k, v in dict(limit=20, offset=0, max_chars=3200, char_offset=0).items():
        p.add_argument("--" + k.replace("_", "-"), type=int, default=v)
    run(main, p)
