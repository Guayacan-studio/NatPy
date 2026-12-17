#!/usr/bin/env python3
"""Minimal CLI-argument test for @response-file expansion (cli.md §1).

Unlike tests/harness/run_tests.py (which drives natpy over source fixtures
to test *compiler behavior*), this exercises argv handling itself: that
`natpy @file` behaves identically to passing the same arguments directly,
that quoted response-file tokens are honored, and that a nested @file is
rejected as a usage error (exit 2), per docs/04-compiler-internals/cli.md §1.

Dependency-free (stdlib only), following the general style of
tests/harness/run_tests.py. Run directly:

    python3 tests/cli/test_response_file.py --natpy build/macos-clang/natpy
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = TESTS_DIR.parent
FIXTURE = TESTS_DIR / "cases" / "list_basic.py"


def run(natpy: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [natpy, *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--natpy", required=True, help="path to the natpy binary")
    args = parser.parse_args()

    if not FIXTURE.exists():
        print(f"FAIL: fixture not found: {FIXTURE}", file=sys.stderr)
        return 1

    failures = 0

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # 1. @file expands to the same result as passing args directly.
        direct = run(args.natpy, ["--check", str(FIXTURE)])
        rsp = tmp_path / "resp.txt"
        rsp.write_text(f"--check\n{FIXTURE}\n")
        via_file = run(args.natpy, [f"@{rsp}"])
        if (direct.returncode, direct.stdout, direct.stderr) != (
            via_file.returncode,
            via_file.stdout,
            via_file.stderr,
        ):
            print("FAIL: @file expansion did not match direct invocation")
            print(f"  direct:   exit={direct.returncode} out={direct.stdout!r} err={direct.stderr!r}")
            print(f"  via_file: exit={via_file.returncode} out={via_file.stdout!r} err={via_file.stderr!r}")
            failures += 1
        else:
            print("PASS: @file expansion matches direct invocation")

        # 2. Quoted tokens (a path-with-a-space style entry) are honored as
        # one logical argument.
        quoted_rsp = tmp_path / "quoted.txt"
        quoted_rsp.write_text(f'"--check" "{FIXTURE}"\n')
        quoted = run(args.natpy, [f"@{quoted_rsp}"])
        if (quoted.returncode, quoted.stdout, quoted.stderr) != (
            direct.returncode,
            direct.stdout,
            direct.stderr,
        ):
            print("FAIL: quoted @file tokens did not match direct invocation")
            failures += 1
        else:
            print("PASS: quoted @file tokens match direct invocation")

        # 3. Multiple @file arguments expand left to right.
        rsp_a = tmp_path / "a.txt"
        rsp_b = tmp_path / "b.txt"
        rsp_a.write_text("--check\n")
        rsp_b.write_text(f"{FIXTURE}\n")
        multi = run(args.natpy, [f"@{rsp_a}", f"@{rsp_b}"])
        if (multi.returncode, multi.stdout, multi.stderr) != (
            direct.returncode,
            direct.stdout,
            direct.stderr,
        ):
            print("FAIL: multiple left-to-right @file arguments did not match direct invocation")
            failures += 1
        else:
            print("PASS: multiple left-to-right @file arguments match direct invocation")

        # 4. Nesting is rejected as a usage error (exit 2).
        outer = tmp_path / "outer.txt"
        inner = tmp_path / "inner.txt"
        inner.write_text(f"--check\n{FIXTURE}\n")
        outer.write_text(f"@{inner}\n")
        nested = run(args.natpy, [f"@{outer}"])
        if nested.returncode != 2:
            print(f"FAIL: nested @file did not exit 2 (got {nested.returncode}): {nested.stderr!r}")
            failures += 1
        else:
            print("PASS: nested @file is rejected with exit code 2")

        # 5. A missing response file is a usage error (exit 2), not a crash.
        missing = run(args.natpy, ["@/no/such/response-file.rsp"])
        if missing.returncode != 2:
            print(f"FAIL: missing @file did not exit 2 (got {missing.returncode}): {missing.stderr!r}")
            failures += 1
        else:
            print("PASS: missing @file is rejected with exit code 2")

    if failures:
        print(f"\n{failures} check(s) failed")
        return 1
    print("\nAll @response-file checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
