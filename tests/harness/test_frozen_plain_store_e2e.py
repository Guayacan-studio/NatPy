#!/usr/bin/env python3
"""Refcount-elision Phase 3c, element stores: codegen-property test.

Emits C++ (`-c`) for `tests/cases/refcount_frozen_plain_stores.py` -- the runtime fixture that checks the same
functions against CPython on both backends -- with the pass on and with `-fno-refcount-opt`, and asserts
(refcount-elision.md, Phase 3c, element stores):

  - a frozen region that stores elements of a list of plain data reads that list's storage once, as a mutable
    `const auto __lb_<L> = <L>->begin();`, and each `L[k] = v` writes it: `__lb_<L>[k] = v;` when `k` is provably
    in range, else checked against the hoisted length with setitem's own message;
  - a list the region only reads keeps the read-only `natpy_cbegin()`;
  - a value type with a `str` field or a user `__init__`, a list of lists, a constructor taking a field default, a
    call that receives the list, an `append` and a rebound list keep `setitem`, with no hoist;
  - `L[k] op= v` and the swap of two elements (`tests/cases/refcount_frozen_updates.py`) read and write the hoisted
    storage, and a `while` region hoists the lists its body and its test index; over a list of `str`, a value type
    with its own `+` or an assignment with a star they stay calls;
  - `-fno-refcount-opt` emits none of it;
  - over `cython.*` numeric scalars (`tests/cases/refcount_frozen_native.py`, `from cython import double as float`)
    the same regions, borrows, frozen loops and plain data stores apply, and `/` stays IEEE division.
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
MODULE = "refcount_frozen_plain_stores"
NATIVE = "refcount_frozen_native"
UPDATES = "refcount_frozen_updates"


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
    for name in (f"{MODULE}.py", f"{NATIVE}.py", f"{UPDATES}.py", "test_registry.py"):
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
        print(f"[frozen_plain_store:{tag}] running:", " ".join(cmd))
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

    # ---- positive: mutable hoist, stores through it, no setitem/getitem ----
    for name, lst, store in (
            ("pair_step", "vs", "__lb_vs[j] = V("),
            ("scale", "xs", "__lb_xs[i] = "),
            ("prefix_sums", "xs", "__lb_xs[i] = "),
            ("fill_squares", "out", "__lb_out[i] = "),
            ("swap_pairs", "ps", "__lb_ps[i] = "),
            ("bump_cells", "cs", "__lb_cs[i] = "),
            ("keep_old_copy", "vs", "__lb_vs[i] = V(")):
        body = fn(cpp_on, name)
        want(f"const auto __lb_{lst} = {lst}->begin();" in body and store in body and
             "setitem(" not in body and "getitem(" not in body,
             f"{name}: `{lst}` hoisted as a mutable begin() and its stores unchecked through it", body)
    ps = fn(cpp_on, "pair_step")
    want(ps.find("__lb_vs = ") < ps.find("< steps;"),
         "pair_step: the hoist belongs before the outermost frozen loop (the `steps` loop)", ps)
    for name in ("store_last", "store_past_end"):
        body = fn(cpp_on, name)
        want(re.search(r"__lb_xs\[rt::natpy_normalize_and_check_index\(.*, __ln_xs, "
                       r"\"list assignment index out of range\"\)\] = ", body) is not None and "setitem(" not in body,
             f"{name}: the store must stay checked against the hoisted length", body)
    ci = fn(cpp_on, "copy_into")
    want("const auto __lb_dst = dst->begin();" in ci and "const auto __lb_src = src->natpy_cbegin();" in ci,
         "copy_into: the written list is hoisted mutable, the one only read stays read-only", ci)

    # ---- negative: no element-store region ----
    for name in ("named_store", "nested_store", "custom_store", "defaulted_store", "calls_with_list", "appends",
                 "rebinds", "store_order"):
        body = fn(cpp_on, name)
        want(body != "" and "->begin()" not in body and "setitem(" in body,
             f"{name}: must keep setitem with no mutable hoist", body)

    # ---- updates and swaps ----
    upd = emit([], "updates", UPDATES)
    for name, lst, store in (("scale_all", "xs", "__lb_xs[i] = "), ("every_operator", "xs", "__lb_xs[i] = "),
                             ("histogram", "bins", "__lb_bins["), ("bubble", "xs", "__lb_xs["),
                             ("rotate", "ys", "__lb_ys["), ("Grid::bump", "self_cells", "__lb_self_cells_f0[i] = ")):
        body = fn(upd, name)
        want(f"__lb_{lst}" in body and "->begin();" in body and store in body and "setitem(" not in body and
             "getitem(" not in body, f"{name}: `{lst}` updated through its hoisted storage", body)
    for name, test in (("insertion_sort", "__lb_xs["), ("find", "__lb_xs["), ("binary_search", ""), ("merge", "")):
        body = fn(upd, name)
        want("const auto __lb_" in body and "getitem(" not in body and "setitem(" not in body and
             any(test in head for head in re.findall(r"while \((.*)\) \{", body)),
             f"{name}: a `while` reads the storage its region hoisted, in its test too", body)
    for name, lst in (("sift_down", "heap"), ("while_else", "xs")):
        body = fn(upd, name)
        want(f"const auto __lb_{lst} = " in body and body.count("while (") == 1,
             f"{name}: the region ends with the loop, so the `else:` clause asks for no guard", body)
    for name in ("growing", "rebound"):
        body = fn(upd, name)
        want(body != "" and "__lb_" not in body, f"{name}: no hoist of a list the loop grows or rebinds", body)
    for name in ("texts", "sums", "starred", "spread", "once"):
        body = fn(upd, name)
        want(body != "" and "->begin()" not in body and "setitem(" in body, f"{name}: must keep setitem", body)

    want("__lb_" not in cpp_off, "-fno-refcount-opt must not hoist list storage", "")

    # ---- native numeric scalars are inert: the same lowering with `from cython import double as float` ----
    nat = emit([], "native", NATIVE)
    adv = fn(nat, "advance")
    want("Body* bi = __lb_bodies[i].get();" in adv and "Body* bj = __lb_bodies[j].get();" in adv and
         "Body* b = __e.get();" in adv and "getitem(" not in adv and "natpy_truediv" not in adv,
         "advance (native double): borrowed elements, a frozen `for b in bodies` and IEEE `/`", adv)
    ir = fn(nat, "ieee_ratio")
    want("__lb_xs[i]" in ir and "natpy_truediv" not in ir, "ieee_ratio: hoisted reads and IEEE `/`", ir)
    for name, lst, store in (("bump", "ps", "__lb_ps[i] = "), ("doubles", "ns", "__lb_ns[i] = ")):
        body = fn(nat, name)
        want(f"const auto __lb_{lst} = {lst}->begin();" in body and store in body and "setitem(" not in body,
             f"{name}: a native-field value type / native int list is plain data", body)

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: frozen regions with plain data element stores (mutable hoist, direct stores)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
