#!/usr/bin/env python3
"""Refcount-elision Phase 3e, function-frozen lists: codegen-property test.

Emits C++ (`-c`) for `tests/cases/refcount_function_frozen_lists.py` -- the runtime fixture that checks the same
functions against CPython on both backends -- with the pass on and with `-fno-refcount-opt`, and asserts
(refcount-elision.md, Phase 3e):

  - a list local bound once at the top of the function to a fresh list, and afterwards only indexed, stored into
    with plain data (`L[k] = v`, `L[k] op= v`), measured or iterated, has its storage and length read once right
    after the binding (`const auto __lb_<L> = <L>->begin();` when stored into, `natpy_cbegin()` when only read), and
    every `L[k]` goes through it, with CPython's normalization and IndexError;
  - a list passed to a call, appended to, aliased, returned, captured by a closure, sliced, `del`-ed or bound twice
    gets no such hoist;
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
MODULE = "refcount_function_frozen_lists"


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
        print(f"[function_frozen:{tag}] running:", " ".join(cmd))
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

    for name, lst, mutable in (("rotate_and_count", "perm", True), ("wraps_and_raises", "xs", True),
                               ("aug_key_once", "xs", True), ("iterates", "fs", True)):
        body = fn(cpp_on, name)
        begin = "->begin();" if mutable else "->natpy_cbegin();"
        # A display of numbers only ever indexed lives on the stack instead (Phase 3e, stack lists).
        stack = f"__lb_{lst} = __st_{lst}.data();" in body and f"std::array<" in body
        want((stack or (f"const auto __lb_{lst} = {lst}{begin}" in body and f"__ln_{lst} = {lst}->len();" in body)) and
             f"{lst}->getitem(" not in body and f"{lst}->setitem(" not in body,
             f"{name}: `{lst}` is read once after its binding and indexed through it", body)
    rc = fn(cpp_on, "rotate_and_count")
    want("\n    const auto __lb_count" not in rc and "\n        const auto __lb_count = count->begin();" in rc,
         "rotate_and_count: `count` goes to a call, so only the loop that updates it hoists it", rc)
    wr = fn(cpp_on, "wraps_and_raises")
    want("natpy_normalize_and_check_index" in wr and "__lb_out" not in wr,
         "wraps_and_raises: indexes stay normalized and checked; the appended `out` is not hoisted", wr)
    for name in ("passed_to_call", "appended", "aliased", "returned", "captured", "sliced", "deleted", "rebound"):
        body = fn(cpp_on, name)
        want(body != "" and "__lb_xs" not in body, f"{name}: no function-level hoist", body)

    want("__lb_" not in cpp_off, "-fno-refcount-opt must not hoist list storage", "")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: function-frozen lists (Phase 3e)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
