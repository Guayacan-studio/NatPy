#!/usr/bin/env python3
"""Refcount-elision Phase 3c (frozen regions) codegen-property test.

Emits C++ (`-c`) for `tests/cases/refcount_frozen_regions.py` -- the runtime fixture that checks the same
functions against CPython on both backends -- with the pass on and with `-fno-refcount-opt`, and asserts the
lowering of each function in both directions (refcount-elision.md, Phase 3c):

  - a frozen region reads each indexed list's storage start and length once, before the loop
    (`const auto __lb_<L> = <L>->natpy_cbegin();`), as outer as the region allows;
  - `L[k]` with `k` a range-loop variable provably in `[0, len(L))` is `__lb_<L>[k]`, with no normalization or
    bounds check; any other index is checked against the hoisted length;
  - `x = L[k]` read only through `->` inside the region is a raw `T* x`, checked or not;
  - a method call, a subscript store, an escape (field, container, call), a rebound list, a read after the
    loop, a store whose old value may belong to a subclass with a `__del__`, or a generator keep the owning
    `Ref<T>` and the `getitem` read (a returned element keeps its handle but still reads the hoisted storage);
  - a Phase 3b list loop (`for x in L`) whose body, or its own rebinding of `x`, may drop an object of a class that
    could be subclassed with a `__del__` is not frozen (the strict scan);
  - `-fno-refcount-opt` emits none of it.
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
MODULE = "refcount_frozen_regions"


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
    for name in (f"{MODULE}.py", "test_registry.py"):
        shutil.copyfile(CASES / name, src / name)

    def emit(extra: list[str], tag: str) -> str:
        odir = work / "out" / tag
        cmd = [args.natpy, str(src), "--main", MODULE, "-c", "--out-dir", str(odir),
               "--cache-dir", str(work / f"cache-{tag}")] + extra
        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        if args.cxx:
            cmd += ["--cxx", args.cxx]
        if args.ar:
            cmd += ["--ar", args.ar]
        print(f"[frozen_region:{tag}] running:", " ".join(cmd))
        p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit the fixture ({tag})")
            print(p.stderr[-4000:])
            sys.exit(1)
        text = (odir / MODULE / "__init__.cpp").read_text(encoding="utf-8")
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

    # ---- positive: hoisted storage, unchecked reads, raw element pointers ----
    adv = fn(cpp_on, "advance")
    want("const auto __lb_bodies = bodies->natpy_cbegin();" in adv and
         "const size_t __ln_bodies = bodies->len();" in adv and
         "Body* bi = __lb_bodies[i].operator->();" in adv and "Body* bj = __lb_bodies[j].operator->();" in adv and
         "getitem(" not in adv and "natpy_normalize_and_check_index" not in adv,
         "advance: both pair-loop locals should be raw pointers into storage hoisted once, with no bounds check", adv)
    want(adv.find("__lb_bodies = ") < adv.find("__rstop = steps"),
         "advance: the hoist belongs before the outermost frozen loop (the `steps` loop)", adv)
    want("Body* b = __lb[__li].operator->();" in adv,
         "advance: `for b in bodies` (field `+=` of floats) should be a frozen loop with a cursor", adv)
    en = fn(cpp_on, "energy")
    want("Body* bi = __lb_bodies[i].operator->();" in en and "Body* bj = __lb_bodies[j].operator->();" in en and
         "getitem(" not in en, "energy: `math.sqrt` in the body keeps the region frozen", en)
    for name, line in (("direct_len", "Body* b = __lb_bodies[i].operator->();"),
                       ("final_cells", "Cell* c = __lb_cells[i].operator->();")):
        body = fn(cpp_on, name)
        want(line in body and "getitem(" not in body, f"{name}: expected `{line}`", body)
    fd = fn(cpp_on, "float_dot")
    want(" = __lb_xs[i];" in fd and
         "__lb_ys[NatPy::rt::natpy_normalize_and_check_index(i, __ln_ys, \"list index out of range\")]" in fd,
         "float_dot: xs[i] (bounded by len(xs)) unchecked, ys[i] checked against ys's hoisted length", fd)

    # ---- checked but still borrowed: the index is not provably in range ----
    for name in ("fixed_count", "from_end", "negative", "rebound_index", "stale_length", "start_unknown"):
        body = fn(cpp_on, name)
        want(re.search(r"Body\* b = __lb_bodies\[NatPy::rt::natpy_normalize_and_check_index\(.*, __ln_bodies, "
                       r"\"list index out of range\"\)\]\.operator->\(\);", body) is not None and "getitem(" not in body,
             f"{name}: the read must stay checked (against the hoisted length) and the local borrowed", body)

    # ---- negative: no region (owning local, live getitem) ----
    for name in ("calls_method", "subscript_store", "escapes_to_field", "escapes_to_list", "escapes_to_call",
                 "list_rebound", "read_after_loop", "field_release", "gen_masses"):
        body = fn(cpp_on, name)
        want(body != "" and "__lb_" not in body and "getitem(" in body and re.search(r"\w+\* [a-z] = ", body) is None,
             f"{name}: must keep the owning local and the checked getitem", body)
    # ---- Phase 3b, strict: a frozen list loop may not drop a value whose class could have a `__del__` ----
    for name in ("list_loop_field_release", "list_loop_target_release"):
        body = fn(cpp_on, name)
        want(body != "" and "natpy_cbegin()" not in body and "__lb" not in body,
             f"{name}: the old value may be a subclass with a `__del__` that empties the list -- no frozen loop", body)
    er = fn(cpp_on, "escapes_by_return")
    want("NatPy::rt::Ref<Body> b = __lb_bodies[i];" in er,
         "escapes_by_return: a returned local stays owning, but still reads the hoisted storage", er)

    want("__lb_" not in cpp_off, "-fno-refcount-opt must not hoist list storage", "")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: frozen regions (hoisted list storage, unchecked in-range reads, borrowed elements)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
