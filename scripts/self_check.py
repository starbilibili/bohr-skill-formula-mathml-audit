"""Offline distribution checks. Never touch the installed example inputs."""

from common import *
import py_compile

sys.path.insert(0, str(ROOT / "examples"))
from run_minimal_demo import demo
from mathml_ast import extract_xml
from mathml_and_symbol_verifier import locks
from formula_reconciler import verify_formula_numbers
from derivation_and_numerical_verifier import evaluate
from formula_corpus_inventory import paragraph_chunks, profile, role


def github(root, strict=False):
    p = root / "GITHUB_URL.txt"
    if not p.is_file():
        return not strict
    return bool(
        re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\n?", p.read_text("utf8"))
    )


def package(strict):
    files = []
    size = 0
    for p in [ROOT, *ROOT.rglob("*")]:
        require(
            not p.is_symlink() and p.name not in (".git", "__pycache__", ".DS_Store"),
            "forbidden " + p.name,
        )
        require(
            stat.S_IMODE(p.stat().st_mode) == (0o755 if p.is_dir() else 0o644), "mode " + p.name
        )
        if p.is_dir():
            continue
        require(
            p.suffix in (".py", ".json", ".md", ".txt", ".csv", ".yaml")
            or p.name == "LICENSE",
            "extension " + p.name,
        )
        s = p.read_bytes().decode("utf8")
        n = p.stat().st_size
        require(n <= 500000 and "\0" not in s, "encoding or size")
        require(
            not re.search(
                r"/(?:Users|home|personal)/|[A-Za-z]:\\{1,2}(?:Users|Windows)|sk-[\w-]{25,}|gh[pousr]_[\w]{24,}|AKIA[A-Z0-9]{16}|code[x]\S*\.jsonl|BEGIN [A-Z ]*PRIVATE KEY|(?:api_key|access_token|password)\s*[:=]\s*['"
                + '"'
                + r"][\w-]{12,}",
                s,
                re.I,
            ),
            "privacy " + p.name,
        )
        size += n
        files.append(p)
        if p.suffix in (".yaml", ".json"):
            load(p)
    expected = 42 + int((ROOT / "GITHUB_URL.txt").is_file())
    require(len(files) == expected and size <= 2000000, "file count or size")
    require(github(ROOT, strict), "invalid or missing GitHub URL")
    skill = (ROOT / "SKILL.md").read_text()
    require(
        re.match(
            r"^---\nname: formula-mathml-parsing-and-audit\ndescription: [^\n]{1,1024}\n---\n",
            skill,
        ),
        "frontmatter",
    )
    require(
        150 <= len(skill.splitlines()) <= 195
        and len(skill.encode("utf8")) <= 7500
        and estimate_tokens(skill) < 3000,
        "skill budget",
    )
    note = (ROOT / "SUBMISSION.md").read_text()
    require(
        50 <= len(note.splitlines()) <= 70
        and re.findall("^## (.*)", note, re.M) == ["好任务", "好作品", "好效果"],
        "submission",
    )
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for p in files:
            if p.suffix == ".py":
                py_compile.compile(str(p), cfile=str(tmp / (p.name + "c")), doraise=True)
        dst = tmp / "copy"
        shutil.copytree(ROOT, dst)
        link = dst / "GITHUB_URL.txt"
        link.unlink(missing_ok=True)
        require(github(dst) and not github(dst, True), "optional URL")
        write(link, "https://invalid.invalid/")
        require(not github(dst), "invalid URL")
        write(link, "https://github.com/starbilibili/bohr-skill-formula-mathml-audit\n")
        require(github(dst, True), "valid URL")
    return len(files), size


def probes():
    seen = []

    def check(label, ok):
        require(ok, label)
        seen.append(label)

    check("SI", all(len(x["dim"]) == 7 for x in RULES["unit_dimensions_and_conversions"].values()))
    check("readers", len(PDF_BACKENDS) >= 5)
    check("date", profile([["visit_date"], ["2020-03-04"]])["visit_date"]["role"] == "time_series")
    check("role", role(Path("scale_policy.xml")) == "paper")
    check("Na", profile([["atom"], ["Na"]])["atom"]["missing"] == 0)
    check(
        "BOM",
        all(
            decode("钠".encode(k))[0] == "钠" for k in ("utf-8-sig", "utf-16", "utf-32", "gb18030")
        ),
    )
    check("bib", next(bib_entries("@article{a-b,title={X}}", []))["bibkey"] == "a-b")
    check(
        "refs",
        "bait" not in dump(paragraph_chunks(["References\nbait\nAppendix A:\nhere"], "D", ".txt")),
    )
    check("bridge", quote_in_text("thermodynamic", "thermo-\ndynamic"))
    check(
        "clauses",
        not overclaim_scan("cannot yet from Fig. 1 or Eq. 2 and related data fully reproduce")
        and overclaim_scan("未核验，但完全复现"),
    )
    check("global", verify_formula_numbers("解析公式总数 2024", {}))
    check("metadata", not verify_formula_numbers({"raw": "解析公式总数 2024"}, {}))
    check("p", not verify_formula_numbers("Stage I-III p=0.001", dict(p_adj=0.001)))
    check("brief", brief_fits("文" * 350) and not brief_fits("文" * 401))
    check("private", strip_private_raw_fields([dict(local_path="tmp")]) == [{}])
    check(
        "closed",
        prune_closed(dict(x=dict(y=1)), dict(properties=dict(x=dict(additionalProperties=False))))
        == dict(x={}),
    )
    check("nullable", not validate_against_contract("x", dict(minLength=None)))
    check(
        "xml",
        extract_xml("<r><math><mfrac><mi>x</mi><mn>2</mn></mfrac></math></r>", "D")[1][0]["latex"]
        == r"\frac{x}{2}",
    )
    for expr in ("1/0", "sqrt(-1)", "ln(0)", "a[0]"):
        try:
            evaluate(expr, {})
        except ValueError:
            check(expr, True)
        else:
            raise ValueError(expr)
    for x in [dict(status="missing", value="0.0"), dict(expression="y=x"), "completed"]:
        try:
            locks(x, True)
        except ValueError:
            check(str(x), True)
        else:
            raise ValueError(x)
    return len(seen)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--strict-github", action="store_true")
    p.add_argument("--stdlib-only", action="store_true")
    a = p.parse_args()
    try:
        n, b = package(a.strict_github)
        probes_count = probes()
        check = demo(True)
        if not a.stdlib_only:
            require(demo(False) == check, "mode mismatch")
        print(dump(dict(files=n, bytes=b, probes=probes_count, **check)))
    except Exception as e:
        print(str(e)[:470], file=sys.stderr)
        sys.exit(2)
