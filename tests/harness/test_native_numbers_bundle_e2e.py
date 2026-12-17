#!/usr/bin/env python3
"""`-fnative-numbers` across library bundles (docs/01-type-system/primitives.md §5).

The option changes how the modules of one build compute -- never a type, a signature or an interface -- so a
library built with it links into a program built without it, and the reverse:

  * the library is built both ways: its `.ntpi` interfaces and its flavor id are the same, byte for byte;
  * a program without the option links the library built with it: the library's own `/` (an out-of-line function,
    an `@__inline__` one compiled in the program from the bundle's header, a `Final` constant the program reads)
    computes IEEE values, while the program's own `/` still raises ZeroDivisionError, and a `list[float]` crosses
    the boundary as a `list[float]`;
  * a program with the option links the library built without it: the other way round.

Usage:
    python3 tests/harness/test_native_numbers_bundle_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, lib_args, reset_workdir, run_binary, run_cmd,
                               toolchain_flag)

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "native-numbers-bundle-e2e"
TAG = "test_native_numbers_bundle_e2e"

OPS = '''from __future__ import annotations

from typing import Final

from natpy import __inline__

THIRD: Final = 1.0 / 3.0


def ratio(a: float, b: float) -> float:
    return a / b


def ratios(xs: list[float], d: float) -> list[float]:
    out: list[float] = []
    for x in xs:
        out.append(x / d)
    return out


@__inline__
def inline_ratio(a: float, b: float) -> float:
    return a / b
'''

MAIN = '''from __future__ import annotations

from numlib.ops import THIRD, inline_ratio, ratio, ratios


def show(f: float) -> str:
    return "inf" if f == f + 1.0 else str(f)


def lib_div(name: str, a: float, b: float) -> None:
    try:
        print(name, show(ratio(a, b)))
    except ZeroDivisionError:
        print(name, "ZeroDivisionError")


def inline_div(a: float, b: float) -> None:
    try:
        print("inline", show(inline_ratio(a, b)))
    except ZeroDivisionError:
        print("inline", "ZeroDivisionError")


def own_div(a: float, b: float) -> None:
    try:
        print("own", show(a / b))
    except ZeroDivisionError:
        print("own", "ZeroDivisionError")


def __main__() -> int:
    lib_div("lib", 1.0, 0.0)
    inline_div(1.0, 0.0)
    own_div(1.0, 0.0)
    xs: list[float] = [3.0, 6.0]
    ys: list[float] = ratios(xs, 3.0)
    print("list", ys[0], ys[1], THIRD > 0.33)
    return 0
'''

NATIVE = ["lib inf", "inline inf"]
PYTHON = ["lib ZeroDivisionError", "inline ZeroDivisionError"]


def fail(message: str, *outputs) -> int:
    print(f"FAIL: {message}")
    for out in outputs:
        if out:
            print(out)
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    workdir = reset_workdir(Path(args.workdir))
    tc = toolchain_flag(args)

    lib_src = workdir / "lib-src"
    (lib_src / "numlib").mkdir(parents=True)
    (lib_src / "numlib" / "__init__.py").write_text("", encoding="utf-8")
    (lib_src / "numlib" / "ops.py").write_text(OPS, encoding="utf-8")
    app_src = workdir / "app-src"
    app_src.mkdir()
    (app_src / "main.py").write_text(MAIN, encoding="utf-8")

    bundles: dict[bool, Path] = {}
    for native in (True, False):
        tag = "native" if native else "python"
        out_parent = workdir / f"bundle-{tag}"
        produce = run_cmd([args.natpy, *tc, "--emit", "library", *(["-fnative-numbers"] if native else []),
                           "-I", str(lib_src), *lib_args(out_parent / "numlib-1.0.0"),
                           "--out-dir", str(workdir / f"lib-out-{tag}"), str(lib_src / "numlib")], TAG)
        if produce.returncode != 0:
            return fail(f"the {tag} library did not build", produce.stdout, produce.stderr)
        bundle = next(out_parent.glob("numlib-1.0.0+*.natpylib"), None)
        if bundle is None:
            return fail(f"the {tag} library: no bundle in {out_parent}")
        bundles[native] = bundle

    if bundles[True].name != bundles[False].name:
        return fail(f"the option changed the flavor: {bundles[True].name} vs {bundles[False].name}")
    native_ntpi = sorted(p.relative_to(bundles[True]) for p in bundles[True].rglob("*.ntpi"))
    python_ntpi = sorted(p.relative_to(bundles[False]) for p in bundles[False].rglob("*.ntpi"))
    if not native_ntpi or native_ntpi != python_ntpi:
        return fail(f"the bundles hold different interfaces: {native_ntpi} vs {python_ntpi}")
    for rel in native_ntpi:
        if (bundles[True] / rel).read_bytes() != (bundles[False] / rel).read_bytes():
            return fail(f"{rel} differs between the two library builds: the option must not change an interface")

    for lib_native in (True, False):
        for app_native in (True, False):
            what = f"a {'native' if app_native else 'python'} program on the {'native' if lib_native else 'python'} library"
            binary = workdir / f"app-{int(lib_native)}{int(app_native)}"
            build = run_cmd([args.natpy, *tc, *(["-fnative-numbers"] if app_native else []),
                             "--lib", str(bundles[lib_native]), "-I", str(app_src), "--main", "main",
                             "-o", str(binary), "--out-dir", str(workdir / f"app-out-{int(lib_native)}{int(app_native)}"),
                             str(app_src / "main.py")], TAG)
            if build.returncode != 0:
                return fail(f"{what}: the build did not exit 0", build.stdout, build.stderr)
            run = run_binary(binary)
            want = (NATIVE if lib_native else PYTHON) + ["own inf" if app_native else "own ZeroDivisionError",
                                                         "list 1.0 2.0 True"]
            got = run.stdout.splitlines()
            if run.returncode != 0 or got != want:
                return fail(f"{what}: expected {want}, got {got} (exit {run.returncode})", run.stderr)

    print("PASS: -fnative-numbers changes no interface and no flavor; each side of a bundle boundary keeps its own")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
