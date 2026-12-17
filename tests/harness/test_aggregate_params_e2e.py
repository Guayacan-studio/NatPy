#!/usr/bin/env python3
"""Fixed tuple and @value_type parameters: codegen-property test.

Emits C++ (`-c`) for `tests/cases/aggregate_param_passing.py` -- the runtime fixture that checks the same functions
against CPython on both backends -- and asserts (value-vs-reference.md §4a):

  - every fixed tuple and @value_type parameter is `const T&`, whatever its size: a 3-`Body` tuple, a `Body`, a
    16-byte `tuple[int, int]` and a 16-byte `Small` alike, in the declaration and the definition;
  - a generator takes its `Body` by value (its frame outlives the call), and an override of a generic base's `T`
    slot takes the concrete type by value, as `T` is;
  - the callee copies a parameter into a mutable local only when its body reassigns it, writes a field of it or
    rebinds it in an unpacking target;
  - the caller copies an argument the call could change -- a module global, a field, a list element -- and passes
    a local or a temporary as is;
  - the same caller copy on the operator paths of `tests/cases/aggregate_operator_args.py`: a binary operator
    (forward and reflected), an in-place dunder, an ordering dunder called by name, `in`, a subscript read, store
    and delete, and a property setter.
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
MODULE = "aggregate_param_passing"
OPERATORS = "aggregate_operator_args"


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
    for name in (f"{MODULE}.py", f"{OPERATORS}.py", "test_registry.py"):
        shutil.copyfile(CASES / name, src / name)

    odir = work / "out"
    cmd = [args.natpy, str(src), "--main", MODULE, "-c", "--out-dir", str(odir), "--cache-dir", str(work / "cache")]
    if args.windows_toolchain:
        cmd += ["--windows-toolchain", args.windows_toolchain]
    if args.cxx:
        cmd += ["--cxx", args.cxx]
    if args.ar:
        cmd += ["--ar", args.ar]
    print("[aggregate_params] running:", " ".join(cmd))
    p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print("FAIL: natpy could not emit the fixture")
        print(p.stderr[-4000:])
        return 1
    header = (odir / MODULE / "__init__.h").read_text(encoding="utf-8")
    cpp = re.sub(r"^#line [^\n]*\n", "", (odir / MODULE / "__init__.cpp").read_text(encoding="utf-8"), flags=re.M)
    failures: list[str] = []

    def fn(name: str) -> str:
        m = re.search(r"^[^\n(]*\b" + name + r"\([^\n]*\)(?: noexcept)? \{\n(.*?)^\}", cpp, re.S | re.M)
        return m.group(0) if m else ""

    def want(cond: bool, msg: str, body: str = "") -> None:
        if not cond:
            failures.append(msg + ("\n" + body if body else ""))

    tuple3 = "std::tuple<double, double, double>"
    bodies = "std::tuple<Body, Body, Body>"
    pair = "std::tuple<int64_t, int64_t>"

    # ---- the signature: always `const T&`, by the type alone ----
    for decl in (f"double bodies_mass(const {bodies}& bs)", f"double trio_sum(const {tuple3}& t)",
                 f"int64_t pair_sum(const {pair}& p)", "Small grow_small(const Small& s)",
                 "named_label(const Named& n)", f"double observe(World* w, const Body& b, const {tuple3}& t)",
                 f"virtual double weigh(const Body& b, const {tuple3}& t)", f"static double total(const {bodies}& bs)",
                 f"double scaled(const {tuple3}& t = "):
        want(decl in header, f"header declares `{decl}`")
    for defn in (f"double trio_sum(const {tuple3}& t)", "Small grow_small(const Small& s)",
                 f"double BiasedScale::weigh(const Body& b, const {tuple3}& t)", "double bump(const Cell& c)"):
        want(defn in cpp, f"source defines `{defn}`")
    want("GeneratorImpl<double> coords(Body b)" in header, "a generator takes its @value_type by value")
    want("put(Body v) override" in header and f"put({tuple3} v) override" in header,
         "an override of a generic base's `T` slot takes the concrete type by value")

    # ---- the callee's own copy: only when its body writes the parameter ----
    for name, copies in (("reassign_trio", [f"{tuple3} t__reassigned = t;"]),
                         ("reassign_body", ["Body b__reassigned = b;"]),
                         ("swap_first", [f"{tuple3} a__reassigned = a;", f"{tuple3} b__reassigned = b;"]),
                         ("bump", ["Cell c__reassigned = c;"]),
                         ("walk", [f"{bodies} bs__reassigned = bs;"]),
                         ("swap_pair", [f"{pair} p__reassigned = p;"])):
        body = fn(name)
        want(all(c in body for c in copies), f"{name}: copies its parameter into a local", body)
    for name in ("trio_sum", "bodies_mass", "observe", "outgrow", "named_label"):
        body = fn(name)
        want(body != "" and "__reassigned" not in body, f"{name}: reads its parameter in place", body)

    # ---- the caller's copy: only of what the call could change ----
    want("rebind_globals_then_read(NatPy::rt::natpy_copy(G_BODY), NatPy::rt::natpy_copy(G_TRIO))" in cpp,
         "module globals are passed as copies")
    want("observe(this, NatPy::rt::natpy_copy(this->sun), NatPy::rt::natpy_copy(this->span))" in cpp,
         "fields are passed as copies")
    want("outgrow(NatPy::rt::natpy_copy(xs->getitem(INT64_C(0))), " in cpp, "a list element is passed as a copy")
    want("s->weigh(NatPy::aggregate_param_passing::body(3.0), t)" in cpp,
         "a temporary and a local are passed as they are")
    want("natpy_copy(natpy_copy" not in cpp.replace("NatPy::rt::", ""), "a pinned read is not copied twice")

    # ---- the caller's copy on the operator paths (a user dunder's `const T&` parameter) ----
    ops = (odir / OPERATORS / "__init__.cpp").read_text(encoding="utf-8")
    for text, what in (("(a + NatPy::rt::natpy_copy(G))", "a binary operator's global operand"),
                       ("(a + NatPy::rt::natpy_copy(a->pts->getitem(INT64_C(0))))", "a binary operator's list element"),
                       ("(NatPy::rt::natpy_copy(SPAN) + a)", "a reflected operator's global operand"),
                       ("a->__iadd__(NatPy::rt::natpy_copy(a->held))", "an in-place dunder's field operand"),
                       ("a->operator<(NatPy::rt::natpy_copy(G))", "an ordering dunder, called by name"),
                       ("a->__contains__(NatPy::rt::natpy_copy(G))", "`in`'s needle"),
                       ("a->__getitem__(NatPy::rt::natpy_copy(SPAN))", "a subscript key"),
                       ("a->__setitem__(NatPy::rt::natpy_copy(SPAN), NatPy::rt::natpy_copy(a->held))",
                        "a subscript store's key and value"),
                       ("a->__delitem__(NatPy::rt::natpy_copy(a->q))", "a subscript delete's key"),
                       ("a->__natpy_set_p(NatPy::rt::natpy_copy(a->q))", "a property setter's value")):
        want(text in ops, f"{what} is passed as a copy: `{text}`")
    want("(a + local)" in ops, "a local operand is passed as is")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: fixed tuple and @value_type parameters are const T&, with callee and caller copies where needed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
