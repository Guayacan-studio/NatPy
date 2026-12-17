#!/usr/bin/env python3
"""End-to-end check for `.natpylib` precompiled library bundles
(docs/04-compiler-internals/library-bundles.md).

Not part of tests/harness/run_tests.py's discovery: that harness drives a
*single* `natpy` invocation per `multi/` project (testing.md §4), but a
library-bundle round trip is inherently two invocations -- a producer build
(`--emit library`) followed by an independent consumer build (`--lib`) --
against two different, non-overlapping module search roots. This script is
the standalone regression test proving the mechanism's actual point
(library-bundles.md requirement 5): the consumer never sees the producer's
`.py` source at all.

Usage:
    python3 tests/harness/test_library_bundle_e2e.py --natpy build/natpy

Intermediate artifacts (the bundle, the copied consumer source, emitted C++,
binaries) land under `--workdir` -- default `.natpy-test-work/library-
bundle-e2e`, a subdirectory of the same persistent `.natpy-test-work/` root
run_tests.py's own fixture runs use (`main()`'s `args.workdir`), rather than
an ephemeral tempdir -- so every harness-managed build artifact lives under
one place on disk, and repeat runs reuse `ccache`'s cache the same way the
rest of the harness already does.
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
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-e2e"

TAG = "test_library_bundle_e2e"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))

    bundle_out = workdir / "producer-out"
    bundle_name = workdir / "mypkg-1.0.0"
    consumer_out = workdir / "consumer-out"
    consumer_bin = workdir / "consumer-bin"

    # Step 1 -- produce the bundle from the producer's own source.
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library",
        "-I", str(PRODUCER_SRC),
        *lib_args(bundle_name),
        "--out-dir", str(bundle_out),
        str(PRODUCER_SRC / "mypkg" / "shapes.py"),
    ], TAG)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: producer build (--emit library) did not exit 0")
        return 1

    bundle_dir = bundle_path(bundle_name)
    if not (bundle_dir / "natpylib-manifest.json").is_file():
        print("FAIL: no natpylib-manifest.json in the produced bundle")
        return 1
    if not (bundle_dir / "interfaces" / "mypkg" / "shapes.ntpi").is_file():
        print("FAIL: no interfaces/mypkg/shapes.ntpi in the produced bundle")
        return 1

    # Step 2 -- stage the consumer in isolation, WITHOUT the producer's
    # source anywhere on disk under this step, so the consumer build can
    # only succeed via the bundle's .ntpi/headers/archive.
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)

    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir),
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(consumer_out),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build (--lib) did not exit 0 (producer source was not on its search path)")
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

    print("PASS: library bundle round-trip (produce --emit library, consume --lib, no producer source)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
