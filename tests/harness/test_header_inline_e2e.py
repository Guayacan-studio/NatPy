#!/usr/bin/env python3
"""`@__inline__` members live in the generated header (docs/04-compiler-internals/cpp-glue.md, `@__inline__`).

A function, method or property marked `@__inline__` is defined `inline` in its module's `.h`, so a caller in
another module -- or in another library bundle -- compiles the body itself and the module's `.cpp` defines nothing
for it. This used to be an `inline` definition inside the `.cpp` alone: harmless at -O0 and a link error (LNK2019 /
undefined reference) once an optimized build dropped the unused definition. So this script builds at optimized
levels, where that mistake shows, and with the real `__emit_cpp__` glue a `@value_type` accessor is made of:

  * two modules of one program: build, run, and the emitted `.h` holds the definitions while the `.cpp` holds none;
  * two bundles: a library built with `--emit library` and a consumer built with `--lib`, whose archive can only
    work because the consumer compiled the bodies from the bundle's header.

A union-parameter function is inline once per signature, and its `unlikely()` guard is a C++20 `[[unlikely]]` branch
that still raises across the module boundary.

Usage:
    python3 tests/harness/test_header_inline_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, lib_args, reset_workdir, run_binary, run_cmd,
                               toolchain_flag, tree_stdlib_flavor)

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "header-inline-e2e"
TAG = "test_header_inline_e2e"

# (flags, what the build is): -Os is the size level whose missing inlining motivated the feature.
LEVELS = [
    (["-Os"], "-Os"),
    (["-O2"], "-O2"),
]

COLUMN = '''from __future__ import annotations

from dataclasses import dataclass

from natpy import __cpp_include__, __emit_cpp__, __inline__, unlikely, value_type

__cpp_include__('<cstdint>', cpp_only=False)

calls: int = 0


@value_type
@dataclass(frozen=True)
class Column:
    base: int
    count: int

    @__inline__
    @staticmethod
    def alloc(n: int) -> int:
        return __emit_cpp__[int]('reinterpret_cast<int64_t>(new int64_t[static_cast<size_t>(n)]())')

    @__inline__
    def put(self, i: int, v: int) -> None:
        __emit_cpp__('reinterpret_cast<int64_t*>(this->base)[i] = v;')

    @__inline__
    def at(self, i: int) -> int:
        return __emit_cpp__[int]('reinterpret_cast<const int64_t*>(this->base)[i]')

    @__inline__
    @property
    def length(self) -> int:
        return self.count

    def release(self) -> None:
        __emit_cpp__('delete[] reinterpret_cast<int64_t*>(this->base);')


class Tally:
    total: int

    def __init__(self) -> None:
        self.total = 0

    @__inline__
    def add(self, v: int) -> None:
        self.total += v

    @__inline__
    @property
    def doubled(self) -> int:
        return bump(self.total) * 2


def bump(x: int) -> int:
    global calls
    calls += 1
    return x


@__inline__
def column_sum(c: Column) -> int:
    result = 0
    for i in range(c.length):
        result += c.at(i)
    return result


@__inline__
def checked_half(x: int | float) -> float:
    if unlikely(x < 0):
        raise ValueError('negative')
    return x / 2
'''

MAIN = '''from __future__ import annotations

import {column} as column


def __main__() -> int:
    n = 1000
    c = column.Column(column.Column.alloc(n), n)
    for i in range(n):
        c.put(i, i * 2)
    total = column.column_sum(c)
    t = column.Tally()
    t.add(total)
    print(c.at(10))
    print(total)
    print(t.doubled)
    print(column.calls)
    print(column.checked_half(9))
    print(column.checked_half(2.5))
    try:
        column.checked_half(-1)
    except ValueError:
        print('ValueError')
    c.release()
    return 0
'''

EXPECTED = ["20", "999000", "1998000", "1", "4.5", "1.25", "ValueError"]

INLINE_DEFINITIONS = ["inline int64_t Column::at(", "inline void Column::put(",
                      "inline int64_t Column::__natpy_get_length(", "inline void Tally::add(",
                      "inline int64_t Tally::__natpy_get_doubled(", "inline int64_t column_sum(",
                      "inline double checked_half(int64_t x) {", "inline double checked_half(double x) {",
                      ") [[unlikely]] {"]


def fail(message: str, *outputs) -> int:
    for out in outputs:
        if out:
            print(out)
    print(f"FAIL: {message}")
    return 1


def check_output(run, what: str) -> int:
    lines = run.stdout.split()
    if run.returncode != 0 or lines != EXPECTED:
        return fail(f"{what} exited {run.returncode} and printed {lines}, expected {EXPECTED}", run.stderr)
    return 0


def check_header(header: Path, what: str) -> int:
    if not header.is_file():
        return fail(f"{what}: no header {header}")
    text = header.read_text(encoding="utf-8")
    missing = [d for d in INLINE_DEFINITIONS if d not in text]
    if missing:
        return fail(f"{what}: the header does not define {missing}")
    return 0


def check_source(source: Path, what: str) -> int:
    text = source.read_text(encoding="utf-8")
    spelled = re.findall(r"\b(?:Column|Tally)::(?:at|put|__natpy_get_length|add|__natpy_get_doubled)\(", text)
    if spelled or re.search(r"\b(?:column_sum|checked_half)\(", text):
        return fail(f"{what}: the .cpp still defines an @__inline__ member: {spelled}")
    if "Column::release(" not in text:
        return fail(f"{what}: the .cpp lost the out-of-line `release` definition")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))
    tc = toolchain_flag(args, with_mode=False)
    # The tree's own stdlib flavor links into every level below (a flavor per level is not shipped).
    stdlib_flavor = ["--stdlib-flavor", tree_stdlib_flavor(args.natpy)]

    # --- two modules of one program --------------------------------------------------------------------------
    two = workdir / "two"
    (two / "src").mkdir(parents=True)
    (two / "src" / "column.py").write_text(COLUMN, encoding="utf-8")
    (two / "src" / "main.py").write_text(MAIN.format(column="column"), encoding="utf-8")
    for index, (flags, what) in enumerate(LEVELS):
        binary = two / f"app-{index}"
        out_dir = two / f"out-{index}"
        build = run_cmd([args.natpy, *tc, *flags, *stdlib_flavor, "-I", str(two / "src"), "--main", "main",
                         "-o", str(binary), "--out-dir", str(out_dir),
                         str(two / "src" / "main.py"), str(two / "src" / "column.py")], TAG)
        if build.returncode != 0:
            return fail(f"two modules at {what}: the build did not exit 0", build.stdout, build.stderr)
        if (rc := check_header(out_dir / "column" / "__init__.h", f"two modules at {what}")) != 0:
            return rc
        if (rc := check_source(out_dir / "column" / "__init__.cpp", f"two modules at {what}")) != 0:
            return rc
        if (rc := check_output(run_binary(binary), f"the two-module program at {what}")) != 0:
            return rc

    # --- two bundles: a library and the consumer of its bundle -----------------------------------------------
    lib_src = workdir / "lib-src"
    (lib_src / "inlinelib").mkdir(parents=True)
    (lib_src / "inlinelib" / "column.py").write_text(COLUMN, encoding="utf-8")
    app_src = workdir / "app-src"
    app_src.mkdir()
    (app_src / "main.py").write_text(MAIN.format(column="inlinelib.column"), encoding="utf-8")
    # A shared-linkage pass last: the body is compiled into the consumer's image, the library's other members are
    # called across the image boundary, and the shared stdlib flavor is the tree's own.
    shared_flavor = ["--stdlib-flavor", tree_stdlib_flavor(args.natpy) + "-shared"]
    passes = [(flags, what, [], stdlib_flavor) for flags, what in LEVELS]
    passes.append((["-Os"], "-Os with --linkage shared", ["--linkage", "shared"], shared_flavor))
    for index, (flags, what, linkage, flavor) in enumerate(passes):
        out_parent = workdir / f"bundle-{index}"
        produce = run_cmd([args.natpy, *tc, "--emit", "library", *flags, *linkage, *flavor, "-I", str(lib_src),
                           *lib_args(out_parent / "inlinelib-1.0.0"), "--out-dir", str(workdir / f"lib-out-{index}"),
                           str(lib_src / "inlinelib" / "column.py")], TAG)
        if produce.returncode != 0:
            return fail(f"the library at {what}: the build did not exit 0", produce.stdout, produce.stderr)
        bundle = next(out_parent.glob("inlinelib-1.0.0+*.natpylib"), None)
        if bundle is None:
            return fail(f"the library at {what}: no bundle in {out_parent}")
        if (rc := check_header(bundle / "include" / "inlinelib" / "column.h", f"the bundle at {what}")) != 0:
            return rc
        binary = workdir / f"consumer-{index}"
        build = run_cmd([args.natpy, *tc, *flags, *linkage, *flavor, "--lib", str(bundle), "-I", str(app_src),
                         "--main", "main", "-o", str(binary), "--out-dir", str(workdir / f"consumer-out-{index}"),
                         str(app_src / "main.py")], TAG)
        if build.returncode != 0:
            return fail(f"the consumer of the bundle at {what}: the build did not exit 0", build.stdout, build.stderr)
        if (rc := check_output(run_binary(binary), f"the consumer of the bundle at {what}")) != 0:
            return rc

    print("PASS: @__inline__ members are defined in the header and inlined across modules and bundles at "
          + ", ".join(what for _, what, _, _ in passes))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
