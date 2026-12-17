#!/usr/bin/env python3
"""Default-argument round trip for `.natpylib` precompiled library bundles
(docs/04-compiler-internals/library-bundles.md).

A trailing omitted argument -- bytes, str, int and method defaults alike -- takes the C++
default argument in the bundle's exported header. A call that skips a defaulted parameter
while passing a later one needs the default *expression*, which the bundle's `.ntpi`
carries as a serialized copy of the producer's AST, so the consumer fills it at the call.

Same standalone-script shape as test_library_bundle_generics_kwonly_e2e.py
(shared scaffolding in bundle_e2e_common.py); folded into run_tests.py's exit
code via LIBRARY_BUNDLE_E2E_SCRIPTS.

Usage:
    python3 tests/harness/test_library_bundle_defaults_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag)

PRODUCER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer_defaults"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer_defaults"
SKIPPED_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer_defaults_skipped"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-defaults-e2e"

TAG = "test_library_bundle_defaults_e2e"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))
    bundle_out = workdir / "producer-out"
    bundle_name = workdir / "deflib-1.0.0"

    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library",
        "-I", str(PRODUCER_SRC),
        *lib_args(bundle_name),
        "--out-dir", str(bundle_out),
        str(PRODUCER_SRC / "deflib" / "framing.py"),
    ], TAG)
    if produce.returncode != 0:
        print(produce.stdout)
        print(produce.stderr)
        print("FAIL: producer build (--emit library) did not exit 0")
        return 1
    bundle_dir = bundle_path(bundle_name)

    # Trailing omitted defaults come from the bundle header's C++ default arguments.
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)
    consumer_bin = workdir / "consumer-bin"
    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir),
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(workdir / "consumer-out"),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build (--lib) did not exit 0")
        return 1
    run = run_binary(consumer_bin)
    if run.returncode != 0:
        print(run.stdout)
        print(run.stderr)
        print(f"FAIL: consumer binary exited {run.returncode}")
        return 1
    if run.stdout.strip() != "11":
        print(f"FAIL: expected stdout '11', got {run.stdout!r}")
        return 1

    # A skipped middle default is filled from the expression the bundle's .ntpi carries.
    skipped_root = workdir / "skipped-src"
    shutil.copytree(SKIPPED_SRC, skipped_root)
    skipped_bin = workdir / "skipped-bin"
    skipped = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_dir),
        "-I", str(skipped_root),
        "-o", str(skipped_bin),
        "--out-dir", str(workdir / "skipped-out"),
        "--main", "main",
        str(skipped_root / "main.py"),
    ], TAG)
    if skipped.returncode != 0:
        print(skipped.stdout)
        print(skipped.stderr)
        print("FAIL: a call skipping a bundled default parameter did not build")
        return 1
    skipped_run = run_binary(skipped_bin)
    if skipped_run.returncode != 0 or skipped_run.stdout.strip() != "ok":
        print(skipped_run.stdout)
        print(skipped_run.stderr)
        print(f"FAIL: skipped-default binary exited {skipped_run.returncode}, stdout {skipped_run.stdout!r}")
        return 1

    print("PASS: library bundle defaults (trailing omissions use the header's default arguments, "
          "a skipped default is filled from the bundle's serialized expression)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
