#!/usr/bin/env python3
"""The stdlib as an ordinary `.natpylib` bundle (docs/04-compiler-internals/library-bundles.md).

Builds `runtime/python/natpy_stdlib` with `--emit library --no-stdlib` (or takes the `o0` bundle a build
of natpy already produced that way, `--stdlib-bundle`), then compiles and runs projects with
`--no-stdlib --lib <that bundle>`, so every stdlib name reaches the consumer only through the bundle's
`.ntpi` interfaces, headers and archive:

  * `tests/multi/stdlib_bundle_consumer/` -- implicit builtins (`sorted`, `len`, exceptions, `list`,
    `dict`), a generic class, `math` and `collections` through the bundle;
  * `tests/multi/stdlib_bundle_shadow/` -- a project module shadows a same-named bundled module.

On Windows it also checks that the archives ask for no 128-bit helper of compiler-rt: LLVM-mingw links them, but a
Clang build for the MSVC ABI, which compiles the same sources, does not.

Usage:
    python3 tests/harness/test_stdlib_bundle_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, run_binary, run_cmd, toolchain_flag

STDLIB_SRC = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "stdlib_bundle_consumer"
SHADOW_SRC = REPO_ROOT / "tests" / "multi" / "stdlib_bundle_shadow"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "stdlib-bundle-e2e"

TAG = "test_stdlib_bundle_e2e"


# The 128-bit integer helpers of compiler-rt that Clang calls instead of emitting the operation.
COMPILER_RT_128 = re.compile(
    rb"__(?:u?div|u?mod)ti3|__u?divmodti4|__mul[ov]?ti[34]|__float(?:un)?ti[sdxt]f|__fix(?:uns)?[sdxt]fti")


def compiler_rt_calls(bundle_dir: Path) -> list[str]:
    """Every compiler-rt 128-bit helper named by an archive of the bundle. An `o0` archive holds native objects, whose
    symbol tables spell the names; one of LTO bitcode might not."""
    return [f"{archive.relative_to(bundle_dir)}: {name.decode()}" for archive in sorted((bundle_dir / "lib").rglob("*.a"))
            for name in sorted(set(COMPILER_RT_128.findall(archive.read_bytes())))]


def build_and_run(args, workdir: Path, bundle_dir: Path, name: str, src: Path, inputs: list[str],
                  no_gc: bool) -> bool:
    root = workdir / f"{name}-src"
    shutil.copytree(src, root)
    exe = workdir / f"{name}-bin"
    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--no-stdlib", "--lib", str(bundle_dir),
        "-I", str(root), "-o", str(exe), "--out-dir", str(workdir / f"{name}-out"),
        "--main", "main", *(["--no-gc"] if no_gc else []), *[str(root / f) for f in inputs],
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print(f"FAIL: {name} build did not exit 0")
        return False
    run = run_binary(exe)
    if run.returncode != 0 or run.stdout.strip() != "ok":
        print(run.stdout)
        print(run.stderr)
        print(f"FAIL: {name} binary exited {run.returncode}, stdout {run.stdout!r}")
        return False
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    parser.add_argument("--stdlib-bundle", default="",
                        help="an `o0` stdlib bundle built the same way (SCons builds one for every natpy it tests), "
                             "used instead of building it here")
    args = parser.parse_args(argv)
    workdir = reset_workdir(Path(args.workdir))
    if args.stdlib_bundle:
        bundle_dir = Path(args.stdlib_bundle)
    else:
        bundle_dir = produce_bundle(args, workdir)
        if bundle_dir is None:
            return 1
    if not (bundle_dir / "interfaces" / "builtins.ntpi").is_file():
        print("FAIL: no interfaces/builtins.ntpi in the stdlib bundle")
        return 1

    if sys.platform == "win32" and (calls := compiler_rt_calls(bundle_dir)):
        print("FAIL: the stdlib needs compiler-rt, which no Clang build for the MSVC ABI links:\n" + "\n".join(calls))
        return 1

    if not build_and_run(args, workdir, bundle_dir, "consumer", CONSUMER_SRC, ["main.py"], no_gc=False):
        return 1
    if not build_and_run(args, workdir, bundle_dir, "shadow", SHADOW_SRC, ["main.py", "math.py"], no_gc=False):
        return 1

    print("PASS: stdlib consumed as a .natpylib bundle (implicit builtins, generics, collections, shadowing)")
    return 0


def produce_bundle(args, workdir: Path) -> Path | None:
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library", "--no-stdlib",
        "-I", str(STDLIB_SRC), "--lib-name", "natpy_stdlib", "--lib-version", "0.1.0", "-o", str(workdir),
        "--out-dir", str(workdir / "stdlib-out"),
        str(STDLIB_SRC),
    ], TAG)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: stdlib bundle build (--emit library --no-stdlib) did not exit 0")
        return None
    return workdir / "natpy_stdlib-0.1.0+o0.natpylib"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
