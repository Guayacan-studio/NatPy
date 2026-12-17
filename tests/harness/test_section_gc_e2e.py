#!/usr/bin/env python3
"""Linking with section GC (cli.md, `-O`; docs/04-compiler-internals/pipeline.md).

From `-O1` up an LLVM-mingw, Apple Clang or MSVC build compiles every function and data object into its own section and
links with dead-section removal (and identical-code folding where the linker has it). The flags are the linker's own
spelling, so a spelling the linker of the machine does not know fails only when something is *linked* at that level --
the default test mode links at `-O0`, where none of it is passed. This script links and runs a program at every level
that turns section GC on, plus the same with it turned off.

Usage:
    python3 tests/harness/test_section_gc_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, reset_workdir, run_binary, run_cmd, toolchain_flag,
                               tree_stdlib_flavor)

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "section-gc-e2e"
TAG = "test_section_gc_e2e"

PROGRAM = '''def __main__() -> int:
    print(7)
    return 0
'''

# (flags, what the build is)
BUILDS = [
    (["-Os"], "-Os (size, section GC)"),
    (["-O1"], "-O1 (section GC)"),
    (["-O2"], "-O2 (section GC)"),
    (["-Os", "--no-section-gc"], "-Os with --no-section-gc"),
]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)

    workdir = reset_workdir(Path(args.workdir))
    source = workdir / "app"
    source.mkdir()
    (source / "main.py").write_text(PROGRAM, encoding="utf-8")
    # the tree's own stdlib flavor links into any level (the flavor of -Os or -O1 may not be among the ones it ships)
    stdlib_flavor = ["--stdlib-flavor", tree_stdlib_flavor(args.natpy)]

    for index, (flags, what) in enumerate(BUILDS):
        binary = workdir / f"app-{index}"
        build = run_cmd([
            args.natpy, *toolchain_flag(args, with_mode=False), *flags, *stdlib_flavor,
            "-I", str(source),
            "-o", str(binary),
            "--out-dir", str(workdir / f"out-{index}"),
            "--main", "main",
            str(source / "main.py"),
        ], TAG)
        if build.returncode != 0:
            print(build.stdout)
            print(build.stderr)
            print(f"FAIL: building at {what} did not exit 0")
            return 1

        run = run_binary(binary)
        if run.returncode != 0 or run.stdout.strip() != "7":
            print(run.stdout)
            print(run.stderr)
            print(f"FAIL: the {what} binary exited {run.returncode} and printed {run.stdout!r}, expected '7'")
            return 1

    print("PASS: link and run at -Os, -O1, -O2 (section GC) and with --no-section-gc")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
