#!/usr/bin/env python3
"""Compile-time budget regression test.

Guards the invariant that makes a NatPy header cheap to `#include`: a
non-generic class's `type_npy7` descriptor -- its `type_npy7::type_npy7()`
constructor and its `s__class__()` singleton -- is *declared* in the `.h` and
*defined* in the generated `.cpp`. When those bodies sit inline in the
header instead, every translation unit that includes it parses (and, once a
precompiled header is in play, instantiates) `make_ref<type>` and the whole
SGCL allocator template chain behind it for classes it never uses. That is
worth ~6x on the end-to-end build of a moderately interconnected project,
and nothing else in the battery would notice it silently coming back.

Generic classes are the deliberate exception: a C++ template's members must
live in the header (generics.md 4), so `Boxed[T]` below is *expected* to
keep its definitions inline. The test asserts both directions rather than a
bare count, so adding an ordinary class can never quietly raise the budget.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# One class of each shape codegen treats differently (emit_header.cpp's
# emit_value_struct / emit_enum_struct / emit_ref_class), so a regression in
# any single path is caught rather than only the common one.
PROJECT = {
    "budget_mod.py": '''from __future__ import annotations
from enum import Enum
from budget_b import Holder
from budget_a import Leaf


class Plain:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n


class WithProp:
    _v: int
    def __init__(self, v: int) -> None:
        self._v = v
    @property
    def v(self) -> int:
        return self._v


class Color(Enum):
    RED = 1
    BLUE = 2


class Boxed[T]:
    item: T
    def __init__(self, item: T) -> None:
        self.item = item
    def get(self) -> T:
        return self.item


def __main__() -> int:
    p: Plain = Plain(1)
    w: WithProp = WithProp(2)
    b: Boxed[int] = Boxed[int](3)
    h: Holder = Holder(Leaf(1))
    print(p.n + w.v + b.get() + Color.RED.value + h.get().n)
    return 0
''',
    # The other half of the budget: a header that only holds references to another module's class forward-declares
    # it (header_deps.h) instead of including that module's header.
    "budget_a.py": '''from __future__ import annotations


class Leaf:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n
''',
    "budget_b.py": '''from __future__ import annotations
from budget_a import Leaf


class Holder:
    leaf: Leaf
    def __init__(self, leaf: Leaf) -> None:
        self.leaf = leaf
    def get(self) -> Leaf:
        return self.leaf
''',
}

# `s__class__` defined inline in a class body, whatever the body -- the shape this test exists to keep out of headers
# for everything but a template.
INLINE_SCLASS = re.compile(r"s__class__\(\)\s*\{")
# Its out-of-line counterpart, `NatPy::rt::Ref<X::type_npy7> X::s__class__() {...}`.
OUT_OF_LINE_SCLASS = re.compile(r"Ref<(\w+)::type_npy7>\s+(\w+)::s__class__\(\)")

EXPECT_INLINE = {"Boxed"}                             # generic: must stay in the .h
EXPECT_OUT_OF_LINE = {"Plain", "WithProp", "Color"}   # non-generic: must move to the .cpp


def classes_with_inline_sclass(header: str) -> set[str]:
    """Names of classes whose `s__class__()` is defined inline in `header`.

    Walks top-level `class <Name>` / `struct <Name>` openings and attributes
    each inline hit to the most recent one -- the emitted header nests the
    `type_npy7` descriptor inside its enclosing class, so the nearest
    preceding class opening is the owner.
    """
    found: set[str] = set()
    current = None
    for line in header.splitlines():
        m = re.match(r"(?:class|struct)\s+(\w+)", line.strip())
        if m and m.group(1) != "type_npy7":
            current = m.group(1)
        if INLINE_SCLASS.search(line) and current is not None:
            found.add(current)
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--cxx", help="C++ compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    work = Path(args.workdir)
    src, out = work / "src", work / "out"
    src.mkdir(parents=True, exist_ok=True)
    for name, text in PROJECT.items():
        (src / name).write_text(text, encoding="utf-8")

    cmd = [args.natpy, str(src), "--main", "budget_mod", "-c", "--out-dir", str(out),
           "--cache-dir", str(work / "cache")]
    if args.windows_toolchain:
        cmd += ["--windows-toolchain", args.windows_toolchain]
    if args.cxx:
        cmd += ["--cxx", args.cxx]
    if args.ar:
        cmd += ["--ar", args.ar]

    print("[compile_time_budget] running:", " ".join(cmd))
    if subprocess.run(cmd, cwd=REPO_ROOT).returncode != 0:
        print("FAIL: natpy could not emit the budget project")
        return 1

    header = out / "budget_mod" / "__init__.h"
    source = out / "budget_mod" / "__init__.cpp"
    if not header.is_file() or not source.is_file():
        print(f"FAIL: expected emitted pair under {out / 'budget_mod'}")
        return 1

    inline = classes_with_inline_sclass(header.read_text(encoding="utf-8"))
    text = source.read_text(encoding="utf-8")
    out_of_line = {m.group(2) for m in OUT_OF_LINE_SCLASS.finditer(text)}
    out_of_line |= set(re.findall(r"^NATPY_RT_CLASS_DEFINE\((\w+), ", text, re.M))

    ok = True
    leaked = inline - EXPECT_INLINE
    if leaked:
        ok = False
        print(f"FAIL: non-generic class(es) {sorted(leaked)} define s__class__() inline in the "
              f"generated header. Every consumer TU now instantiates make_ref<type> (and SGCL's "
              f"allocator chain) for them. See emit_header.cpp's emit_type_descriptor `cpp_out`.")
    if missing_inline := EXPECT_INLINE - inline:
        ok = False
        print(f"FAIL: generic class(es) {sorted(missing_inline)} no longer define s__class__() in "
              f"the header -- a template's members cannot live in the .cpp (generics.md 4).")
    if missing := EXPECT_OUT_OF_LINE - out_of_line:
        ok = False
        print(f"FAIL: expected out-of-line s__class__() definitions in the generated .cpp for "
              f"{sorted(missing)}; found {sorted(out_of_line)}.")

    # `budget_b.h` only holds a `Ref<Leaf>`: it forward-declares the class, does not include `budget_a.h`, and its
    # `Holder` constructor and destructor are defined in `budget_b.cpp`, which does include it.
    b_header = (out / "budget_b" / "__init__.h").read_text(encoding="utf-8")
    b_source = (out / "budget_b" / "__init__.cpp").read_text(encoding="utf-8")
    if "class Leaf;" not in b_header or "budget_a/__init__.h" in b_header:
        ok = False
        print("FAIL: budget_b.h must forward-declare `class Leaf;` and not include budget_a/__init__.h "
              "(-fforward-decl-imports, header_deps.h).")
    if "budget_a/__init__.h" not in b_source or "Holder::Holder()" not in b_source:
        ok = False
        print("FAIL: budget_b.cpp must include budget_a/__init__.h and define Holder::Holder() out of line.")

    if ok:
        print(f"PASS: type-descriptor definitions stay out of the header "
              f"(out-of-line: {sorted(out_of_line)}; inline, generic only: {sorted(inline)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
