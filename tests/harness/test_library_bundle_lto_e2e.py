#!/usr/bin/env python3
"""LTO variant of test_library_bundle_e2e.py
(docs/04-compiler-internals/library-bundles.md §5.7).

A `-flto` archive holds LLVM thin-LTO bitcode objects, not native machine
code (pipeline.md §3's existing stdlib-flavor note, restated for bundles in
library-bundles.md §5.7): the producer compiles the bundle's objects with
`-flto`, and the consumer must *also* build with `-flto` for the link to
succeed at all -- this script proves that round trip works end to end (not
just that `-flto` is accepted as a flag), and is the regression test for
"a bundle's LTO flavor slot is actually linkable from the archive it
produced," which is the sharper compatibility requirement §5.7 documents
(thin-LTO bitcode is compiler-version-coupled, unlike a native object).

It then builds the bundle again with its own archive split into one archive per
object (`NATPY_ARCHIVE_SPLIT_BYTES=1`, the test-only override of the limit that
splits a `lib.exe` archive before it reaches 4 GiB, library-bundles.md §5.1):
the slot's `link` list must name every part in order, and a consumer that uses
code from each part must link and run. LTO objects are the ones big enough to
need the split on MSVC, so the split is checked on the same LTO build.

Usage:
    python3 tests/harness/test_library_bundle_lto_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag, tree_stdlib_flavor)

PRODUCER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-lto-e2e"

TAG = "test_library_bundle_lto_e2e"


# A second module of the bundle, so the split bundle has objects for more than one archive: it uses `shapes`, and
# the consumer uses both.
SPLIT_EXTRA_MODULE = """from __future__ import annotations

from mypkg.shapes import Point


def doubled_total(p: Point) -> int:
    return p.total() * 2
"""

SPLIT_CONSUMER = """from __future__ import annotations

from mypkg.shapes import Point
from mypkg.units import doubled_total


def __main__() -> int:
    p: Point = Point(3, 4)
    print(p.total() + doubled_total(p))
    return 0
"""


def check_split_archive(args, workdir: Path, stdlib_flavor: list[str]) -> bool:
    """The bundle's own archive, split into one archive per object, is listed part by part in the slot and links."""
    producer_root = workdir / "split-producer-src"
    shutil.copytree(PRODUCER_SRC, producer_root)
    (producer_root / "mypkg" / "units.py").write_text(SPLIT_EXTRA_MODULE, encoding="utf-8")
    bundle_name = workdir / "split" / "mypkg-1.0.0"
    bundle_out = workdir / "split-producer-out"
    env = dict(os.environ, NATPY_ARCHIVE_SPLIT_BYTES="1")
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library", "-flto", *stdlib_flavor,
        "-I", str(producer_root),
        *lib_args(bundle_name),
        "--out-dir", str(bundle_out),
        str(producer_root / "mypkg" / "shapes.py"),
        str(producer_root / "mypkg" / "units.py"),
    ], TAG, env=env)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: split producer build (NATPY_ARCHIVE_SPLIT_BYTES=1) did not exit 0")
        return False
    bundle_dir = next(bundle_name.parent.glob(bundle_name.name + "+*.natpylib"), None)
    if bundle_dir is None:
        print("FAIL: the split producer build wrote no bundle")
        return False
    shutil.rmtree(bundle_out)

    manifest = json.loads((bundle_dir / "natpylib-manifest.json").read_text(encoding="utf-8"))
    slot = manifest["targets"][0]
    link = slot["link"]
    msvc = link[0].endswith(".lib")
    first, extension = ("mypkg", ".lib") if msvc else ("libmypkg", ".a")
    expected = [first + extension] + [f"{first}_{i}{extension}" for i in range(2, len(link) + 1)]
    if len(link) < 2 or link != expected:
        print(f"FAIL: the split slot should list {first}{extension}, {first}_2{extension}, ... in order, got {link}")
        return False
    slot_dir = bundle_dir / "lib" / slot["platform"] / slot["backend"]
    on_disk = sorted(p.name for p in slot_dir.iterdir())
    if on_disk != sorted(link):
        print(f"FAIL: the split slot holds {on_disk}, but its manifest lists {link}")
        return False

    consumer_root = workdir / "split-consumer-src"
    consumer_root.mkdir()
    (consumer_root / "main.py").write_text(SPLIT_CONSUMER, encoding="utf-8")
    consumer_bin = workdir / "split-consumer-bin"
    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir), "-flto", *stdlib_flavor,
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(workdir / "split-consumer-out"),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build against the split bundle did not exit 0")
        return False
    run = run_binary(consumer_bin)
    if run.returncode != 0 or run.stdout.strip() != "21":
        print(run.stdout)
        print(run.stderr)
        print(f"FAIL: the consumer of the split bundle exited {run.returncode}, expected stdout '21'")
        return False
    print(f"[{TAG}] the split bundle's slot lists {link}")
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))

    bundle_out = workdir / "producer-out"
    bundle_name = workdir / "mypkg-1.0.0"
    # `-flto` on top of the mode flags can derive a flavor this tree does not ship; the tree's own stdlib
    # flavor (LTO or not) links into an LTO build either way.
    stdlib_flavor = ["--stdlib-flavor", tree_stdlib_flavor(args.natpy)]
    consumer_out = workdir / "consumer-out"
    consumer_bin = workdir / "consumer-bin"

    # Step 1 -- produce the bundle WITH -flto: its archive's objects are
    # thin-LTO bitcode, not native machine code.
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library", "-flto", *stdlib_flavor,
        "-I", str(PRODUCER_SRC),
        *lib_args(bundle_name),
        "--out-dir", str(bundle_out),
        str(PRODUCER_SRC / "mypkg" / "shapes.py"),
    ], TAG)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: producer build (--emit library -flto) did not exit 0")
        return 1

    bundle_dir = next(bundle_name.parent.glob(bundle_name.name + "+*-lto.natpylib"), bundle_path(bundle_name))

    # The archive must not depend on the machine and tree that built it: an MSVC `/GL` object compiled with a
    # precompiled header needs that .pch again when the consumer links (C1083), so the consumer below builds
    # after the producer's whole build directory is gone, as when a published bundle is used elsewhere.
    shutil.rmtree(bundle_out)
    # ".a" (ar/llvm-ar, Clang/GCC) or ".lib" (lib.exe, MSVC) --
    # write_library_bundle's own archive_path branch, driver.cpp.
    archives = list(bundle_dir.glob("lib/*/*/*.a")) + list(bundle_dir.glob("lib/*/*/*.lib"))
    if not archives:
        print("FAIL: no archive found in the produced bundle")
        return 1

    # Step 2 -- the consumer, ALSO built with -flto, links against the
    # bitcode archive successfully. (pipeline.md §3 / library-bundles.md
    # §5.7's "the project must itself be compiled/linked with -flto for
    # them to link" is stated as the general expectation across linkers;
    # this script only asserts the positive case it can portably check --
    # some LTO-aware linkers, e.g. Apple's ld64, may still successfully
    # auto-invoke LTO codegen from embedded bitcode even without -flto on
    # the *consumer's* command line, so a "without -flto this must fail" is
    # not a reliable cross-linker assertion and isn't made here.)
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)

    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir), "-flto", *stdlib_flavor,
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(consumer_out),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build (--lib ... -flto) did not exit 0")
        return 1

    run = run_binary(consumer_bin)
    if run.returncode != 0:
        print(run.stdout)
        print(run.stderr)
        print(f"FAIL: consumer binary exited {run.returncode}")
        return 1
    if run.stdout.strip() != "7":
        print(f"FAIL: expected stdout '7', got {run.stdout!r}")
        return 1

    if not check_split_archive(args, workdir, stdlib_flavor):
        return 1

    print("PASS: LTO library bundle round-trip (-flto on both producer and consumer, producer build tree removed; "
          "own archive split into several)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
