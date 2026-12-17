#!/usr/bin/env python3
"""Refcount-elision Phase 3d, guarded indexes and unrolled constant loops: codegen-property test.

Emits C++ (`-c`) for `tests/cases/refcount_frozen_guarded.py` -- the runtime fixture that checks the same
functions against CPython on both backends, lists too short included -- with the pass on and with
`-fno-refcount-opt`, and asserts (refcount-elision.md, Phase 3d):

  - a region whose indexes run over `range(..., C)`, C an int literal or the module's own `Final` int, tests
    `C <= len(L)` once, after hoisting, and emits the loop twice: unchecked `__lb_L[k]` reads and stores when the
    test holds, the checked ones of Phase 3c when it does not;
  - range loops of a constant trip count of at most 8 inside the region (`range(N)`, `range(i + 1, N)`) carry
    `NATPY_UNROLL_FULL`; the region's own `range(steps)` does not;
  - a parameter named like the constant and a `Final` bool are no constant: no guard, no unrolling;
  - `-fno-refcount-opt` emits none of it;
  - over fixed tuples (`tests/cases/refcount_frozen_tuples.py`): `len(t)` and `n = len(t)` are constants, a homogeneous
    tuple's in-range slot is read in place (`natpy_tuple_slot`) and `x = t[k]` borrows it, a heterogeneous one converts
    it unchecked, a constant above the arity keeps `natpy_tuple_getitem`, and a tuple rebound in the loop is not
    borrowed from.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import reset_workdir

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES = REPO_ROOT / "tests" / "cases"
MODULE = "refcount_frozen_guarded"
TUPLES = "refcount_frozen_tuples"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    work = reset_workdir(Path(args.workdir))
    src = work / "src"
    src.mkdir(parents=True, exist_ok=True)
    for name in (f"{MODULE}.py", f"{TUPLES}.py", "test_registry.py"):
        shutil.copyfile(CASES / name, src / name)

    def emit(extra: list[str], tag: str, module: str = MODULE) -> str:
        odir = work / "out" / tag
        cmd = [args.natpy, str(src), "--main", module, "-c", "--out-dir", str(odir),
               "--cache-dir", str(work / f"cache-{tag}")] + extra
        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        if args.cxx:
            cmd += ["--cxx", args.cxx]
        if args.ar:
            cmd += ["--ar", args.ar]
        print(f"[frozen_guarded:{tag}] running:", " ".join(cmd))
        p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit the fixture ({tag})")
            print(p.stderr[-4000:])
            sys.exit(1)
        text = (odir / module / "__init__.cpp").read_text(encoding="utf-8")
        return re.sub(r"^#line [^\n]*\n", "", text, flags=re.M)

    cpp_on = emit([], "on")
    cpp_off = emit(["-fno-refcount-opt"], "off")
    failures: list[str] = []

    def fn(cpp: str, name: str) -> str:
        m = re.search(r"^[^\n(]*\b" + name + r"\([^\n]*\)(?: noexcept)? \{\n(.*?)^\}", cpp, re.S | re.M)
        return m.group(0) if m else ""

    def want(cond: bool, msg: str, body: str) -> None:
        if not cond:
            failures.append(f"{msg}; got:\n{body}")

    def branches(body: str, lst: str) -> tuple[str, str]:
        guard = f"<= static_cast<int64_t>(__ln_{lst}), 1)) {{"
        if guard not in body or "} else {" not in body:
            return "", ""
        fast, slow = body.split(guard, 1)[1].split("} else {", 1)
        return fast, slow

    for name, lst, c in (("pairs", "ps", 5), ("sum_first", "xs", 3), ("fill_literal", "xs", 4),
                         ("pair_products", "xs", 5)):
        body = fn(cpp_on, name)
        want(f"NATPY_BUILTIN_EXPECT(INT64_C({c}) <= static_cast<int64_t>(__ln_{lst}), 1)" in body,
             f"{name}: one guard `{c} <= len({lst})` on entry", body)
        fast, slow = branches(body, lst)
        want(fast != "" and "natpy_normalize_and_check_index" not in fast and f"__lb_{lst}[i]" in fast,
             f"{name}: the guarded copy indexes the hoisted storage unchecked", body)
        want("natpy_normalize_and_check_index" in slow, f"{name}: the other copy keeps the checks", body)
        want("NATPY_UNROLL_FULL" in fast and "NATPY_UNROLL_FULL" in slow, f"{name}: the constant loop is unrolled", body)
    p = fn(cpp_on, "pairs")
    fast, _ = branches(p, "ps")
    want(fast.count("NATPY_UNROLL_FULL") == 3 and "__lb_ps[j] = " in fast,
         "pairs: `range(N)`, `range(i + 1, N)` and the update loop unroll; the pair store is unchecked", p)
    want(not re.search(r"NATPY_UNROLL_FULL\s*for \(int64_t __i = __rstart; __i < __rstop; __i \+= 1\) \{\s*int64_t _ ", p),
         "pairs: the region's own `range(steps)` is not unrolled", p)
    # No constant guard (Phase 3d). A parameter bound gets the box guard of Phase 3f instead, so that region is
    # emitted twice, each copy unrolling only the outer `range(1)`; a `Final` bool is no int bound at all.
    body = fn(cpp_on, "shadowed")
    want(body != "" and "NATPY_BUILTIN_EXPECT(INT64_C(" not in body and "natpy_index_box_ok<1>" in body and
         body.count("NATPY_UNROLL_FULL") == 2,
         "shadowed: no constant: a box guard, and only the outer `range(1)` unrolls", body)
    body = fn(cpp_on, "bool_bound")
    want(body != "" and "NATPY_BUILTIN_EXPECT(" not in body and body.count("NATPY_UNROLL_FULL") == 1,
         "bool_bound: no constant: no guard, and only the outer `range(1)` unrolls", body)

    want("NATPY_UNROLL_FULL" not in cpp_off and "__ln_" not in cpp_off, "-fno-refcount-opt must emit none of it", "")

    # ---- fixed tuples: the length is part of the type ----
    tup = emit([], "tuples", TUPLES)
    p = fn(tup, "pairs")
    want("Body* bi = NatPy::rt::natpy_tuple_slot<NatPy::rt::Ref<Body>>(bs, static_cast<size_t>(i)).operator->();" in p and
         "Body* bj = NatPy::rt::natpy_tuple_slot<NatPy::rt::Ref<Body>>(bs, static_cast<size_t>(j)).operator->();" in p and
         p.count("NATPY_UNROLL_FULL") == 2 and "natpy_tuple_getitem" not in p,
         "pairs: in-place slots, borrowed bodies, `range(n)` / `range(i + 1, n)` unrolled", p)
    t = fn(tup, "total")
    want("natpy_tuple_slot<int64_t>(t, static_cast<size_t>(i))" in t and "NATPY_UNROLL_FULL" in t,
         "total: `range(len(t))` reads the slots in place and unrolls", t)
    m = fn(tup, "mixed_mass")
    want("natpy_tuple_getitem_unchecked<NatPy::rt::Ref<Body>>(t, static_cast<size_t>(i))" in m and "Body* b" not in m,
         "mixed_mass: a heterogeneous tuple converts its slot unchecked and does not borrow", m)
    pa = fn(tup, "past_arity")
    want("natpy_tuple_getitem<NatPy::rt::Ref<Body>>(t, i)" in pa and "natpy_tuple_slot" not in pa,
         "past_arity: a constant above the arity keeps the checked read", pa)
    rb = fn(tup, "rebinds")
    want("natpy_tuple_slot" in rb and "Body* b" not in rb, "rebinds: a tuple rebound in the loop is not borrowed from", rb)
    tup_off = emit(["-fno-refcount-opt"], "tuples-off", TUPLES)
    want("natpy_tuple_slot" not in tup_off and "NATPY_UNROLL_FULL" not in tup_off,
         "-fno-refcount-opt must not read tuple slots in place", "")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: guarded region indexes, fixed tuple slots and unrolled constant loops (Phase 3d)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
