# Ref-heavy micro-benchmark for the refcount-elision pass
# (docs/04-compiler-internals/refcount-elision.md). Build twice under
# --no-gc with -DNATPY_RT_REFCOUNT_STATS -- once with -frefcount-opt, once
# with -fno-refcount-opt -- and compare the retain/release tallies and wall
# time. See bench/run_refcount_ab.sh.
from __future__ import annotations
from natpy import __emit_cpp__


class Vec:
    x: int
    y: int
    z: int

    def __init__(self, x: int, y: int, z: int) -> None:
        self.x = x
        self.y = y
        self.z = z


# borrowed parameter: only ever dereferenced
def dot(a: Vec, b: Vec) -> int:
    return a.x * b.x + a.y * b.y + a.z * b.z


# borrowed params, and passes them straight through to `dot`
def sq_dist(a: Vec, b: Vec) -> int:
    d = dot(a, b)
    return dot(a, a) - 2 * d + dot(b, b)


# cursor: `p` aliases the parameter, only dereferenced, parameter reused
def spread(base: Vec, k: int) -> int:
    p = base
    acc = p.x + p.y + p.z
    return acc * k + base.x


# move: `cur` is rebound each step at a true last use
def walk(start: Vec, n: int) -> int:
    cur = start
    total = 0
    i = 0
    while i < n:
        nxt = Vec(cur.x + 1, cur.y + 1, cur.z + 1)
        total = total + dot(cur, nxt)
        cur = nxt
        i = i + 1
    return total


def __main__() -> int:
    __emit_cpp__("#if defined(NATPY_RT_REFCOUNT_STATS)\n"
                 "    NatPy::rt::natpy_refcount_stats_retains().store(0);\n"
                 "    NatPy::rt::natpy_refcount_stats_releases().store(0);\n"
                 "#endif")
    a = Vec(1, 2, 3)
    b = Vec(4, 5, 6)
    checksum = 0
    i = 0
    while i < 200000:
        checksum = checksum + sq_dist(a, b)
        checksum = checksum + spread(a, 3)
        checksum = checksum + walk(b, 4)
        i = i + 1
    print(checksum)
    __emit_cpp__(
        "#if defined(NATPY_RT_REFCOUNT_STATS)\n"
        "    std::fprintf(stderr, \"retains=%llu releases=%llu\\n\",\n"
        "        (unsigned long long)NatPy::rt::natpy_refcount_stats_retains().load(),\n"
        "        (unsigned long long)NatPy::rt::natpy_refcount_stats_releases().load());\n"
        "#endif")
    return 0
