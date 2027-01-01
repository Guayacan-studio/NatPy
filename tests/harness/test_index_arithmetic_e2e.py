#!/usr/bin/env python3
"""The arithmetic of a guarded index (refcount-elision.md Phase 3f, operator-ir.md §4): codegen-property test.

Emits C++ (`-c`) for the runtime fixture `tests/cases/refcount_frozen_index_arithmetic.py` and asserts, by the names of its
functions, that one named `boxed_*` has a region behind an entry guard whose first copy computes with C++'s own operators
only and whose second keeps the wrapping runtime's, and that one named `kept_*` keeps one wherever it computes.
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
MODULE = "refcount_frozen_index_arithmetic"
WRAPPING = re.compile(r"natpy_i(?:add|sub|mul|neg)\(")
GUARDED = re.compile(r"^( *)if \(NATPY_BUILTIN_EXPECT\(([^\n]*natpy_index_(?:box_)?ok[^\n]*), 1\)\) \{\n(.*?)^\1\} else \{\n(.*?)^\1\}\n",
                     re.S | re.M)
# What a `boxed_*` or `kept_*` function must spell in its first copy (None: anywhere).
SPELLED = {
    "boxed_one": "__lb_d[(i * 12 + k)]",
    "boxed_left": "__lb_d[(base + w * i)]",
    "boxed_stencil": "__lb_x[((r - 1) * w + c)]",
    "boxed_three": "__lb_d[((i * b + j) * c + k)]",
}
# The operations of a `kept_*` function that the first copy of its region keeps on the runtime's.
KEPT = {
    "kept_value": "natpy_iadd(rt::natpy_imul(i, w), 1)",
    "kept_local": "int64_t at = rt::natpy_imul(r, w);",
}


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
    src.mkdir(parents=True)
    for name in (f"{MODULE}.py", "test_registry.py"):
        shutil.copyfile(CASES / name, src / name)
    cmd = [args.natpy, str(src), "--main", MODULE, "-c", "--out-dir", str(work / "out"), "--cache-dir", str(work / "cache")]
    for flag, value in (("--windows-toolchain", args.windows_toolchain), ("--cxx", args.cxx), ("--ar", args.ar)):
        if value:
            cmd += [flag, value]
    print("[index_arithmetic] running:", " ".join(cmd))
    p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print(f"FAIL: natpy could not emit the fixture\n{p.stderr[-4000:]}")
        return 1
    text = (work / "out" / MODULE / "__init__.cpp").read_text(encoding="utf-8")
    text = re.sub(r"^#line [^\n]*\n", "", text, flags=re.M)
    bodies = {m.group(1): m.group(0)
              for m in re.finditer(r"^[^\n(;]*\b(\w+)\([^\n]*\)(?: noexcept)? \{\n.*?^\}", text, re.S | re.M)}

    failures: list[str] = []
    for name in re.findall(r"def ((?:boxed|kept)_\w+)\(", (src / f"{MODULE}.py").read_text(encoding="utf-8")):
        body = bodies.get(name, "")
        guarded = GUARDED.search(body)
        fast, slow = (guarded.group(3), guarded.group(4)) if guarded else ("", "")
        if name.startswith("boxed_"):
            if guarded is None:
                failures.append(f"{name}: expected a region behind a guard; got:\n{body}")
            elif WRAPPING.search(fast) or not WRAPPING.search(slow):
                failures.append(f"{name}: expected plain arithmetic in the first copy only; got:\n{body}")
            if SPELLED.get(name, "") not in fast:
                failures.append(f"{name}: expected {SPELLED[name]} in the first copy; got:\n{body}")
        elif not WRAPPING.search(fast if guarded else body):
            failures.append(f"{name}: expected a wrapping operation; got:\n{body}")
        if KEPT.get(name, "") not in fast:
            failures.append(f"{name}: expected {KEPT[name]} in the first copy; got:\n{body}")

    for f in failures:
        print("FAIL:", f)
    if failures:
        return 1
    print("PASS: the arithmetic of guarded indexes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
