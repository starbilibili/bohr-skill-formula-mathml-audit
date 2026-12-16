"""Two synthetic cases. All writes stay in a private copy."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from common import *
from derivation_and_numerical_verifier import core_hash

STAGES = "formula_corpus_inventory mathml_and_symbol_verifier derivation_and_numerical_verifier formula_reconciler contract_compiler consistency_auditor".split()


def roots(folder, key):
    return (
        folder / ("minimal_case" if key == "A" else "missing_branch_case"),
        folder / "audit work",
        folder / "audit output",
    )


def prepare(folder, key):
    i, w, o = roots(folder, key)
    shutil.copytree(HERE / i.name, i)
    data = load(HERE / "minimal_case_replay.json")[key]
    for k in ("plan", "payload"):
        write(w / ("formula_audit_" + k + ".json"), data[k])
    write(w / "draft.md", data["draft"])
    write(w / "review.json", data["review_overlay"])
    return i, w, o


def cli(paths, stage, stdlib=True, expect=0, extra=()):
    i, w, o = paths
    args = [
        sys.executable,
        "-B",
        ROOT / "scripts" / (STAGES[stage] + ".py"),
        "--input",
        i,
        "--work",
        w,
        "--output",
        o,
    ]
    if stage == 2:
        args.extend(["--review-overlay", w / "review.json", "--rollback-verify"])
    if stage == 4:
        args.append("--append-missing-claims")
    if stdlib:
        args.append("--stdlib-only")
    p = subprocess.run(args + list(extra), capture_output=True, text=True, timeout=60)
    require(p.returncode == expect, (stage, p.returncode, p.stdout, p.stderr))
    return p


def exercise(folder, key, stdlib):
    paths = prepare(folder, key)
    i, w, o = paths
    for step in range(6):
        cli(paths, step, stdlib)
    result = load(o / "result.json")
    v = load(o / "formula_snapshot.json")
    gates = load(w / "gate_report.json")
    require(
        list(gates["gates"].values()) == ["pass"] * 8 and len(list(o.iterdir())) == 8, "artifacts"
    )
    require(any(x.get("rollback_verify") == 1 for x in load(o / "tool_trace.json")), "rollback")
    require(result["status"] == ("complete" if key == "A" else "partial"), "status")
    if key == "A":
        require(
            [x["diagnosis"] for x in v["numerical_checks"]]
            == ["verified_within_tolerance", "unit_scale_error"],
            "units",
        )
        require(v["variable_table"][1]["range"] == "positive", "overlay")
    else:
        require(
            len(result["verified_reported_metrics_and_conditions"]) == 2
            and all(
                x["branch_status"] == "insufficient_evidence" for x in result["abstained_branches"]
            ),
            "abstention",
        )
    return core_hash(v)


def demo(stdlib=False):
    with tempfile.TemporaryDirectory(prefix="formula demo ") as td:
        hashes = {k: exercise(Path(td) / k, k, stdlib) for k in "AB"}
        return dict(branches=hashes, sha256=digest(hashes), A="complete", B="partial", gates=16)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--stdlib-only", action="store_true")
    print(dump(demo(p.parse_args().stdlib_only)))
