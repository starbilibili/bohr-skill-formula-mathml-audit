"""Read bounded context from one relative input path. No shell dispatch."""

from common import *


def main(a):
    inv = inventory(a.work)
    path = safe_boundary(a.input, a.relative)
    raw = readable(path).read_bytes()
    TraceLogger(a.work).log(sha256=digest(raw))
    return dict(size=len(raw), excerpt=decode(raw)[0][a.offset : a.offset + 350])


if __name__ == "__main__":
    p = BatchParser()
    p.add_argument("relative")
    p.add_argument("--offset", type=int, default=0)
    run(main, p)
