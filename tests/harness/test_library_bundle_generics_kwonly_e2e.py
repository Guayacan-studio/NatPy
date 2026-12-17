#!/usr/bin/env python3
"""Generics + keyword-only-parameters round trip for `.natpylib` precompiled
library bundles (docs/04-compiler-internals/library-bundles.md).

library-bundles.md §2 documents that a generic class's/function's body
ships as inline header source, never precompiled object code -- "the
consumer still instantiates and compiles it" itself. This script is the
regression test proving that actually works end to end for keyword-only
parameters (functions-and-calls.md's keyword-only-parameter section)
combined with generics (known-gaps.md #5/#6's fix): a generic free function
whose bundle struct is templated over its own required keyword-only
parameter's type, a method using only its class's own type parameter, and
a generic method (its own extra type parameter) on that same generic
class -- all declared once in the producer (tests/multi/
library_bundle_producer_generics/genlib/pair.py), built with `--emit
library`, and instantiated/compiled/run by an entirely separate consumer
build (tests/multi/library_bundle_consumer_generics/main.py) that never
has the producer's `.py` source on its own module search path.

Same standalone-script shape as test_library_bundle_e2e.py (both share
tests/harness/bundle_e2e_common.py's argparse/toolchain-flag/workdir-reset
helpers) -- not part of tests/harness/run_tests.py's ordinary discovery,
folded into that harness's own exit code via LIBRARY_BUNDLE_E2E_SCRIPTS/
run_library_bundle_e2e_suite() instead (testing.md §8).

Usage:
    python3 tests/harness/test_library_bundle_generics_kwonly_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag)

PRODUCER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer_generics"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer_generics"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-generics-kwonly-e2e"

TAG = "test_library_bundle_generics_kwonly_e2e"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))

    bundle_out = workdir / "producer-out"
    bundle_name = workdir / "genlib-1.0.0"
    consumer_out = workdir / "consumer-out"
    consumer_bin = workdir / "consumer-bin"

    # Step 1 -- produce the bundle from the producer's own source.
    produce = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library",
        "-I", str(PRODUCER_SRC),
        *lib_args(bundle_name),
        "--out-dir", str(bundle_out),
        str(PRODUCER_SRC / "genlib" / "pair.py"),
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
    if not (bundle_dir / "interfaces" / "genlib" / "pair.ntpi").is_file():
        print("FAIL: no interfaces/genlib/pair.ntpi in the produced bundle")
        return 1
    # The generic bodies' only vehicle across the bundle boundary is the
    # exported header itself (library-bundles.md §2/§3) -- confirm it's
    # actually present, not just the interface/manifest scaffolding.
    if not (bundle_dir / "include" / "genlib" / "pair.h").is_file():
        print("FAIL: no include/genlib/pair.h in the produced bundle")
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
    if run.stdout.strip() != "33":
        print(f"FAIL: expected stdout '33', got {run.stdout!r}")
        return 1

    print("PASS: generics + keyword-only-parameters library bundle round-trip "
          "(generic free function, class-generic method, and method-own-generic method, "
          "all instantiated from a --lib consumer with no producer source present)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
