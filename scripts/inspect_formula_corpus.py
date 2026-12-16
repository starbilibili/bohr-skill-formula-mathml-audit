from common import *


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

    cap = max(80, min(a.max_chars, 6000)) - 55
    off = max(0, a.offset)
    out = []
    for i, s in enumerate(filtered()):
        if i < off:
            continue
        if len(out) >= max(1, min(50, a.limit)) or cap < 10:
            break
        if not out:
            s = s[max(0, a.char_offset) :]
        if len(s) > cap and out:
            break
        out.append(s[:cap])
        cap -= len(s) + 1
        if len(s) > len(out[-1]):
            print(out[-1] + f"\n--offset {i} --char-offset {a.char_offset + len(out[-1])}")
            TraceLogger(a.work).log()
            return
    if not out or cap >= -1:
        print("\n".join(out) + f"\n--offset {off + len(out)}")
    TraceLogger(a.work).log()


if __name__ == "__main__":
    p = BatchParser()
    for k in "list artifacts formulas tables metrics conditions faults workflows".split():
        p.add_argument("--" + k, action="store_true")
    for k in "formula doc para search regex".split():
        p.add_argument("--" + k)
    for k, v in dict(limit=20, offset=0, max_chars=6000, char_offset=0).items():
        p.add_argument("--" + k.replace("_", "-"), type=int, default=v)
    run(main, p)
