#!/usr/bin/env python3
"""Embedded-source fallback variant of test_library_bundle_e2e.py
(docs/04-compiler-internals/library-bundles.md §5.5/§5.6).

Simulates "the producer never had access to a machine that can build the
consumer's target" by building the bundle with `--target fake-target-xyz`
(a triple no consumer's host will ever match) and `--embed-source`. The
consumer, resolving its own (real) host triple, finds no matching
`lib/<triple>/...` slot and must fall back to compiling the bundle's
embedded `src/*.cpp` directly (§5.6) rather than failing outright.

Also regression-checks the fix that keeps the bundle directory itself
read-only during that fallback: the compiled `.o` must land under the
consumer's own `--out-dir`, never inside the bundle's `src/` tree.

Usage:
    python3 tests/harness/test_library_bundle_embedded_source_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag)

PRODUCER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-embedded-source-e2e"

TAG = "test_library_bundle_embedded_source_e2e"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))

    bundle_name = workdir / "mypkg-1.0.0"

    # Step 1 -- produce a bundle for a target no real consumer host will
    # ever match, WITH embedded source.
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library", "--embed-source", "--target", "fake-target-xyz",
        "-I", str(PRODUCER_SRC),
        *lib_args(bundle_name),
        "--out-dir", str(workdir / "producer-out"),
        str(PRODUCER_SRC / "mypkg" / "shapes.py"),
    ], TAG)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: producer build (--emit library --embed-source) did not exit 0")
        return 1

    bundle_dir = bundle_path(bundle_name)
    manifest_text = (bundle_dir / "natpylib-manifest.json").read_text()
    if '"embeds_source": true' not in manifest_text:
        print(f"FAIL: manifest does not declare embeds_source: true:\n{manifest_text}")
        return 1
    src_cpp = bundle_dir / "src" / "mypkg" / "shapes.cpp"
    if not src_cpp.is_file():
        print("FAIL: no src/mypkg/shapes.cpp embedded in the bundle")
        return 1

    # Step 2 -- consume WITHOUT --target (defaults to the real host triple,
    # which the bundle has no slot for): must fall back to compiling the
    # embedded source rather than failing outright.
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)
    consumer_out = workdir / "consumer-out"
    consumer_bin = workdir / "consumer-bin"

    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir), "-v",
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(consumer_out),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build (--lib against a bundle with no matching target slot) did not exit 0")
        return 1
    if "falling back to embedded source" not in build.stderr:
        print("FAIL: verbose log does not show the source-fallback path was taken:")
        print(build.stderr)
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

    # The bundle itself must stay untouched -- the compiled .o belongs under
    # the consumer's own --out-dir, never inside the (shared, read-only)
    # bundle directory.
    bundle_object_files = list(bundle_dir.rglob("*.o"))
    if bundle_object_files:
        print(f"FAIL: bundle directory was written into during the fallback compile: {bundle_object_files}")
        return 1
    staged_object = consumer_out / "__lib_src__" / "0" / "mypkg" / "shapes.o"
    if not staged_object.is_file():
        print(f"FAIL: expected the fallback-compiled object at '{staged_object}'")
        return 1

    print("PASS: embedded-source fallback (no matching target slot -> compile from bundle's src/, "
          "bundle directory left untouched)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
