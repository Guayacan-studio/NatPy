#!/usr/bin/env python3
"""Codegen-property test of expressions lowered without the object or the call their plain reading needs.

Emits C++ (`-c`) for fixtures that the harness also runs against CPython on both backends, and asserts:

  - `for b in data` over a `bytes` or a `bytearray` runs over its storage, with no iterator (control-flow.md §1);
  - a list display that a loop, an unpacking or a fold uses up is an array, and none of them makes a list (§4a);
  - `x ** 2` and `x ** 3` are multiplications (operators-dunders.md §5a);
  - a display of many string literals is one table, a short one the literals themselves (strings.md §2).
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
    shutil.copyfile(CASES / "test_registry.py", src / "test_registry.py")
    failures: list[str] = []

    def emit(module: str) -> str:
        shutil.copyfile(CASES / f"{module}.py", src / f"{module}.py")
        odir = work / "out" / module
        cmd = [args.natpy, str(src), "--main", module, "-c", "--out-dir", str(odir), "--cache-dir", str(work / f"cache-{module}")]
        for flag, value in (("--windows-toolchain", args.windows_toolchain), ("--cxx", args.cxx), ("--ar", args.ar)):
            if value:
                cmd += [flag, value]
        print("[direct_lowerings] running:", " ".join(cmd))
        p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit {module}")
            print(p.stderr[-4000:])
            sys.exit(1)
        return re.sub(r"^#line [^\n]*\n", "", (odir / module / "__init__.cpp").read_text(encoding="utf-8"), flags=re.M)

    def fn(cpp: str, name: str) -> str:
        m = re.search(r"^[^\n(]*\b" + name + r"\([^\n]*\)(?: noexcept)? \{\n(.*?)^\}", cpp, re.S | re.M)
        return m.group(0) if m else ""

    def want(cond: bool, msg: str, body: str) -> None:
        if not cond:
            failures.append(f"{msg}; got:\n{body}")

    cpp = emit("loops_over_bytes")
    want("for (const uint8_t __b : " in fn(cpp, "checksum"), "checksum: `bytes` read in place", fn(cpp, "checksum"))
    body = fn(cpp, "test_bytearray_changed_by_the_body")
    want("->natpy_cdata()[__li]" in body and "__it->" not in body, "a bytearray is read live, by index", body)
    want("__it->" not in fn(cpp, "test_comprehensions"), "comprehensions over bytes", fn(cpp, "test_comprehensions"))

    cpp = emit("displays_used_once")
    for name in ("each_once", "test_loops", "test_folds"):
        body = fn(cpp, name)
        want("std::array<int64_t, 3>{" in body, f"{name}: the items of a display in an array", body)
    body = fn(cpp, "test_loops_over_objects")
    want("& pet : std::array<" in body or "__e : std::array<" in body, "objects are read where they lie", body)
    body = fn(cpp, "test_folds")
    want("natpy_sum_of(" in body and "natpy_best_of<true>(" in body and "natpy_one_is<" in body, "folds of arrays", body)

    cpp = emit("int_powers")
    want("natpy_int_power<2>(" in fn(cpp, "square") and "natpy_int_power<3>(" in fn(cpp, "cube") and
         "natpy_int_pow(" in fn(cpp, "power"), "only a literal 2 or 3 is unrolled", fn(cpp, "square"))

    cpp = emit("string_literal_tables")
    for name in ("words", "unique", "counted", "names", "pairs"):
        body = fn(cpp, name)
        want("natpy_literals<" in body and '"_s' not in body, f"{name}: the literals as one table", body)
    want("natpy_literals<" not in fn(cpp, "maybe") and '"m0"_s' in fn(cpp, "maybe"), "a `str | None` slot keeps its literals",
         fn(cpp, "maybe"))

    for f in failures:
        print("FAIL:", f)
    if not failures:
        print("PASS: direct lowerings")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
