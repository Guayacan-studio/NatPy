#!/usr/bin/env python3
"""How a compiled program ends (docs/02-runtime-library/exceptions.md §2, modules.md §6).

Builds tests/multi/program_exit once and runs it four ways, each printing one `PASS <n>` / `FAIL <n>: reason` line:

  1. `__main__` returns 0: exit status 0, the atexit callback runs
  2. an exception escapes `__main__`, raised inside a handler: CPython's report on stderr -- the handled exception, the
     connecting sentence, then `program_exit.ExitError: escaped` -- exit status 1, and the atexit callback still runs
  3. a runtime-raised IndexError escapes: `IndexError: list index out of range` on stderr, exit status 1
  4. `sys.exit(3)`: exit status 3, nothing reported

Usage:
    python3 tests/harness/test_program_exit_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, run_cmd, toolchain_flag

TAG = "test_program_exit_e2e"
PROGRAM = REPO_ROOT / "tests" / "multi" / "program_exit"
EXE = ".exe" if sys.platform == "win32" else ""
RUN_TIMEOUT_SECONDS = 200


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "program_exit")
    args = parser.parse_args()
    workdir = reset_workdir(Path(args.workdir).resolve())
    exe = workdir / f"program_exit{EXE}"
    proc = run_cmd([args.natpy, *toolchain_flag(args), "-I", str(PROGRAM), "--main", "program_exit",
                    "--out-dir", str(workdir / "out"), "--cache-dir", str(workdir / "cache"), "-o", str(exe),
                    str(PROGRAM / "program_exit.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        print("FAIL: the program did not build")
        return 1
    failures = 0
    cases = [
        ("", 0, ["mode ", "atexit ran"], []),
        ("raise", 1, ["mode raise", "atexit ran"],
         ["ValueError: first\n\nDuring handling of the above exception, another exception occurred:\n\n"
          "program_exit.ExitError: escaped\n"]),
        ("index", 1, ["mode index", "atexit ran"], ["IndexError: list index out of range\n"]),
        ("exit", 3, ["mode exit", "atexit ran"], []),
    ]
    for number, (mode, status, stdout, stderr) in enumerate(cases, start=1):
        run = subprocess.run([str(exe), mode], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=RUN_TIMEOUT_SECONDS)
        problems = []
        if run.returncode != status:
            problems.append(f"exit status {run.returncode}, expected {status}")
        if run.stdout.splitlines() != stdout:
            problems.append(f"stdout {run.stdout!r}, expected the lines {stdout!r}")
        if stderr and stderr[0] not in run.stderr:
            problems.append(f"stderr {run.stderr!r} lacks {stderr[0]!r}")
        if not stderr and run.stderr:
            problems.append(f"unexpected stderr {run.stderr!r}")
        if problems:
            failures += 1
            print(f"FAIL {number}: " + "; ".join(problems))
        else:
            print(f"PASS {number}")
    if failures:
        print(f"FAIL: {failures} of {len(cases)} program endings")
        return 1
    print("PASS: a returned status, an escaping exception and sys.exit end the program as in CPython")
    return 0


if __name__ == "__main__":
    sys.exit(main())
