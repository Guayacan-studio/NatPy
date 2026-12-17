#!/usr/bin/env python3
"""Chain variant of test_library_bundle_e2e.py: a library that consumes
another library, and a final consumer that registers both together
(docs/04-compiler-internals/library-bundles.md §10's "producer that is
simultaneously a consumer" / "two bundles at once" implementation-status
entries).

Three stages, none sharing a module search root with either of the others:

1. Bundle A (tests/multi/library_bundle_producer/) -- ordinary `--emit
   library`, unchanged from test_library_bundle_e2e.py.
2. Bundle B (tests/multi/library_bundle_producer_b/) -- imports A's
   `mypkg.shapes.Point` via `--lib <bundle A>`, and is itself built with
   `--emit library`. Proves a bundle producer can simultaneously be a
   bundle consumer: B's own compile step needs A's header (for
   `Rectangle`'s `Point`-typed fields) but not A's archive (archiving does
   not resolve external symbols, only linking an executable does).
3. Consumer C (tests/multi/library_bundle_consumer_chain/) -- registers
   BOTH bundle A and bundle B via two `--lib` flags. This is the necessary
   case, not an arbitrary one: C's own source only imports `pkgb.rect`, but
   `Rectangle`'s fields are `Point`-typed, so both A's header (for the
   generated C++ to compile at all) and A's archive (for the linker to
   resolve `Point`'s methods B's own code calls) are needed even though
   C's `.py` never mentions `mypkg.shapes` directly -- this is the proof
   that a single `--lib B` is not sufficient here.

Usage:
    python3 tests/harness/test_library_bundle_chain_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag)

PRODUCER_A_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer"
PRODUCER_B_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer_b"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer_chain"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-chain-e2e"

TAG = "test_library_bundle_chain_e2e"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))

    # Stage 1 -- bundle A.
    bundle_a_name = workdir / "mypkg-1.0.0"
    produce_a = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library", "--lib-distribution", "mypkg-dist",
        "-I", str(PRODUCER_A_SRC),
        *lib_args(bundle_a_name),
        "--out-dir", str(workdir / "a-out"),
        str(PRODUCER_A_SRC / "mypkg" / "shapes.py"),
    ], TAG)
    if produce_a.returncode != 0:
        print(produce_a.stdout)
        print(produce_a.stderr)
        print("FAIL: bundle A build did not exit 0")
        return 1
    bundle_a = bundle_path(bundle_a_name)

    # Stage 2 -- bundle B, itself a consumer of bundle A.
    bundle_b_name = workdir / "pkgb-1.0.0"
    produce_b = run_cmd([
        args.natpy, *toolchain_flag(args), "--emit", "library",
        "--lib", str(bundle_a),
        "-I", str(PRODUCER_B_SRC),
        *lib_args(bundle_b_name),
        "--out-dir", str(workdir / "b-out"),
        str(PRODUCER_B_SRC / "pkgb" / "rect.py"),
    ], TAG)
    if produce_b.returncode != 0:
        print(produce_b.stdout)
        print(produce_b.stderr)
        print("FAIL: bundle B build (a library consuming --lib bundle A) did not exit 0")
        return 1
    bundle_b = bundle_path(bundle_b_name)
    if not (bundle_b / "interfaces" / "pkgb" / "rect.ntpi").is_file():
        print("FAIL: no interfaces/pkgb/rect.ntpi in bundle B")
        return 1

    # The manifests record the chain (library-bundles.md §4): A names its distribution and imports no bundle; B,
    # whose module imports A's `mypkg.shapes`, lists A -- and only A, never the stdlib -- as a dependency.
    manifest_a = json.loads((bundle_a / "natpylib-manifest.json").read_text(encoding="utf-8"))
    manifest_b = json.loads((bundle_b / "natpylib-manifest.json").read_text(encoding="utf-8"))
    if manifest_a.get("distribution") != "mypkg-dist" or "distribution" in manifest_b:
        print(f"FAIL: distribution of A/B: {manifest_a.get('distribution')!r}/{manifest_b.get('distribution')!r}, "
              "expected 'mypkg-dist'/absent")
        return 1
    if manifest_a.get("dependencies"):
        print(f"FAIL: bundle A imports no bundle but lists dependencies {manifest_a['dependencies']!r}")
        return 1
    if manifest_b.get("dependencies") != [{"name": "mypkg", "version": "1.0.0"}]:
        print(f"FAIL: bundle B's dependencies are {manifest_b.get('dependencies')!r}, expected [mypkg 1.0.0]")
        return 1
    if not manifest_b.get("natpy_compiler_version"):
        print("FAIL: bundle B's manifest records no natpy_compiler_version")
        return 1

    # Stage 3 -- consumer C, registering BOTH bundles.
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)
    consumer_bin = workdir / "consumer-bin"

    # Sanity check first: --lib bundle B alone must NOT be sufficient (the
    # scenario this test exists to prove) -- Rectangle's Point-typed fields
    # need bundle A's header/archive too, even though C's .py never
    # mentions mypkg.shapes directly.
    build_b_only = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_b),
        "-I", str(consumer_root),
        "-o", str(workdir / "consumer-bin-b-only"),
        "--out-dir", str(workdir / "consumer-out-b-only"),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build_b_only.returncode == 0:
        print("FAIL: consumer build with only --lib B unexpectedly succeeded "
              "(expected it to need --lib A too, for Point)")
        return 1

    build = run_cmd([
        args.natpy, *toolchain_flag(args), "--lib", str(bundle_a), "--lib", str(bundle_b),
        "-I", str(consumer_root),
        "-o", str(consumer_bin),
        "--out-dir", str(workdir / "consumer-out"),
        "--main", "main",
        str(consumer_root / "main.py"),
    ], TAG)
    if build.returncode != 0:
        print(build.stdout)
        print(build.stderr)
        print("FAIL: consumer build with --lib A --lib B did not exit 0")
        return 1

    run = run_binary(consumer_bin)
    if run.returncode != 0:
        print(run.stdout)
        print(run.stderr)
        print(f"FAIL: consumer binary exited {run.returncode}")
        return 1
    if run.stdout.strip() != "12":
        print(f"FAIL: expected stdout '12', got {run.stdout!r}")
        return 1

    print("PASS: chained library bundles (A <- B <- consumer using both A and B)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
