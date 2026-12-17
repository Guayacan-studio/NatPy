#!/usr/bin/env python3
"""Refcount-elision Phases 3e-3g and store-effects sequence reads: codegen-property test.

Emits C++ (`-c`) for `tests/cases/refcount_frozen_sequences.py` -- the runtime fixture that checks the same functions
against CPython on both backends -- with the pass on and with `-fno-refcount-opt`, and asserts
(refcount-elision.md, Phases 3e-3g; store-effects.md §2):

  - an array a region indexes is hoisted (`natpy_cdata()`, `natpy_len()`, `natpy_kind()`) and the region is
    dispatched once on its element kind, each case reading it as its own C type (`natpy_raw_load<int32_t>`);
  - an affine index (`at + w`, `y * out_pitch + x * 4 + 3`, `n - 1 - i`) gets one box guard at the region's entry
    (`natpy_index_box_ok`) and is unchecked in the copy that runs when the guards hold;
  - a field-chain list is hoisted (`__lb_self_items_f0`), in a `while` region too, and a call of a loop-safe function
    keeps its region;
  - a bytearray region stores through its hoisted storage, its byte range checked first;
  - a display of numbers only ever indexed lives in a `std::array`, `xs.extend([...])` appends without a list,
    `array(tc, [...])` builds the array from the values, and an unstepped slice copy goes through `natpy_copy_slice`;
  - no element read of a field pins it (`natpy_copy(...)->getitem` never appears);
  - `-fno-refcount-opt` emits none of the region lowering.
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
MODULE = "refcount_frozen_sequences"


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
        print(f"[frozen_sequences:{tag}] running:", " ".join(cmd))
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

    body = fn(cpp_on, "Tracker::differs")
    want("(src)->natpy_kind()" in body and "switch (__tk_src)" in body and
         "natpy_raw_load<int32_t>(__lb_src, " in body and "natpy_raw_load<int64_t>(__lb_src, " in body and
         body.count("natpy_index_box_ok<1>") == 2 and "default: {" in body,
         "differs: the array is hoisted, dispatched on its kind and its affine indexes guarded once", body)
    body = fn(cpp_on, "Tracker::remember")
    want("natpy_raw_store<" in body and "natpy_range_status_for<" in body and "_range_error(" in body,
         "remember: an array store in a dispatched region writes the raw storage after its range check", body)
    body = fn(cpp_on, "Tracker::total")
    want(re.search(r"const auto __lb_self_items_f\d+ = \(this->items\)->natpy_cbegin\(\);", body) is not None and
         "while (" in body and
         "this->items->getitem(" not in body,
         "total: the field list of a `while` region is hoisted", body)
    body = fn(cpp_on, "Tracker::blended")
    want(re.search(r"__lb_self_items_f\d+\[i\]", body) is not None and "clamp01(" in body and "lerp(" in body,
         "blended: the loop-safe calls keep the region, whose guarded read is unchecked", body)
    body = fn(cpp_on, "grow")
    want("natpy_index_box_ok<2>" in body and "__lb_pixels[at] = static_cast<uint8_t>(" in body and
         "byte must be in range(0, 256)" in body and "(source)->natpy_cdata()" in body,
         "grow: two-variable box guards; the bytearray stores go through the hoisted storage", body)
    body = fn(cpp_on, "mirror")
    want("natpy_index_box_ok<1>" in body, "mirror: `n - 1 - i` is guarded once", body)
    body = fn(cpp_on, "nine")
    want("std::array<double, 4> __st_xs" in body and "__lb_xs[INT64_C(2)]" in body and "make_ref<list" not in body,
         "nine: the display lives on the stack and its constant indexes are unchecked", body)
    body = fn(cpp_on, "Edits::add")
    want(body.count("->append(") == 6 and "make_ref<list" not in body,
         "Edits.add: `extend` of a display appends each value, without a list", body)
    body = fn(cpp_on, "custom")
    want("::natpy_from_values(" in body and "make_ref<list" not in body,
         "custom: `array(tc, [...])` builds the array from the values", body)
    body = fn(cpp_on, "test_slice_copies")
    want(body.count("->natpy_copy_slice(") == 5,
         "test_slice_copies: every slice copy between reads tries the in-place path (not one from a call)", body)
    want("natpy_copy(this->shadow)->getitem" not in cpp_on and not re.search(r"natpy_copy\([^;]*\)->getitem", cpp_on),
         "no element read pins its sequence", "")
    want("natpy_kind()" not in cpp_off and "natpy_index_box_ok" not in cpp_off and "__lb_" not in cpp_off,
         "-fno-refcount-opt must emit none of the region lowering", "")

    if failures:
        print("FAIL: test_frozen_sequences_e2e")
        for f in failures:
            print("FAIL: " + f)
            print("=" * 72)
        return 1
    print("PASS: frozen regions over arrays, byte sequences, field chains and while loops; allocations removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
