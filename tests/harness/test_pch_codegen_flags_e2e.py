#!/usr/bin/env python3
"""The precompiled header is built with the codegen flags of the objects that use it (pipeline.md "Precompiled header").

cl.exe checks the optimization flags of a `/Yu` compile against those of the `/Yc` compile that made the `.pch`; on a
mismatch it warns C4653, ignores the command-line option and compiles the translation unit *unoptimized*. NatPy once
built the PCH without `/O*`, `/Gy`, `/Gw`, so every optimized MSVC build ran at -O0 speed with only a warning.

This script builds a small program at `-Os` with the PCH, with `--verbose` so the compiler command lines are visible, and
checks that
  * the PCH command line carries the optimization (and section) flags the object compiles carry,
  * on MSVC the object compiles promote C4653/C4605 to errors (`/we4653 /we4605`), and with --no-section-gc neither
    the PCH nor the objects carry `/Gy /Gw`,
  * the program still builds and runs,
  * on MSVC (when `dumpbin` is found) the generated object is optimized: `__main__` has `total`
    inlined, which an unoptimized object never does.

Usage:
    python3 tests/harness/test_pch_codegen_flags_e2e.py --natpy build/natpy [--windows-toolchain msvc]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, reset_workdir, run_binary, run_cmd, toolchain_flag,
                               tree_stdlib_flavor)

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "pch-codegen-flags-e2e"
TAG = "test_pch_codegen_flags_e2e"

PROGRAM = '''def total(n: int) -> int:
    s: int = 0
    i: int = 0
    while i < n:
        s += i * 3
        i += 1
    return s


def __main__() -> int:
    print(total(1000))
    return 0
'''
EXPECTED = str(sum(i * 3 for i in range(1000)))


def running_lines(output: str) -> list[str]:
    return [line for line in output.splitlines() if "running:" in line]


def is_pch_command(line: str, msvc: bool) -> bool:
    return ("/Yc" in line) if msvc else ("c++-header" in line)


def build(args, source: Path, workdir: Path, name: str, extra: list[str]):
    out = workdir / f"out-{name}"
    binary = workdir / f"app-{name}"
    result = run_cmd([
        args.natpy, *toolchain_flag(args, with_mode=False), "-O", "s", "-v", "--stdlib-flavor",
        tree_stdlib_flavor(args.natpy), *extra,
        "-I", str(source), "-o", str(binary), "--out-dir", str(out), "--main", "main", str(source / "main.py"),
    ], TAG)
    return result, binary, out


def find_dumpbin() -> str | None:
    found = shutil.which("dumpbin")
    if found:
        return found
    return None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    msvc = args.windows_toolchain == "msvc"

    workdir = reset_workdir(Path(args.workdir))
    source = workdir / "app"
    source.mkdir()
    (source / "main.py").write_text(PROGRAM, encoding="utf-8")

    result, binary, out = build(args, source, workdir, "pch", [])
    output = result.stdout + "\n" + result.stderr
    if result.returncode != 0:
        print(output)
        print("FAIL: building at -Os with the PCH did not exit 0")
        return 1

    lines = running_lines(output)
    pch_lines = [line for line in lines if is_pch_command(line, msvc)]
    if len(pch_lines) != 1:
        print(output)
        print(f"FAIL: expected exactly one PCH compile in the verbose output, found {len(pch_lines)}")
        return 1
    pch = pch_lines[0]
    uses = (lambda line: "/Yu" in line) if msvc else (lambda line: "-include" in line.split() or "-include-pch" in line)
    objects = [line for line in lines if uses(line)]
    if not objects:
        print(output)
        print("FAIL: no object compile uses the PCH, so the check below proves nothing")
        return 1

    expected = ["/O1", "/Os", "/Gy", "/Gw"] if msvc else ["-Os"]
    missing = [flag for flag in expected if flag not in pch.split()]
    if missing:
        print(pch)
        print(f"FAIL: the PCH command line lacks {missing}, which the object compiles carry")
        return 1
    for line in objects:
        absent = [flag for flag in expected if flag not in line.split()]
        if absent:
            print(line)
            print(f"FAIL: an object compile lacks {absent}: the PCH and its users no longer share one flag list")
            return 1

    if msvc:
        for line in objects:
            if "/we4653" not in line.split() or "/we4605" not in line.split():
                print(line)
                print("FAIL: a /Yu compile does not promote C4653/C4605 to errors")
                return 1

    if msvc:
        status = check_no_section_gc(args, source, workdir)
        if status:
            return status

    run = run_binary(binary)
    if run.returncode != 0 or run.stdout.strip() != EXPECTED:
        print(run.stdout, run.stderr)
        print(f"FAIL: the program exited {run.returncode} and printed {run.stdout!r}, expected {EXPECTED!r}")
        return 1

    if msvc and find_dumpbin():  # the harness runs under the vcvars environment, which has it
        status = check_msvc_object_optimized(args, source, workdir, out)
        if status:
            return status
    elif msvc:
        print("note: dumpbin not on PATH; skipped the object-code check")

    print("PASS: the PCH takes the optimization flags of its users" + ("; every /Yu compile promotes C4653 to an error" if msvc else ""))
    return 0


def check_no_section_gc(args, source: Path, workdir: Path) -> int:
    """With --no-section-gc neither the PCH nor the objects take /Gy /Gw."""
    result, _, _ = build(args, source, workdir, "nogc", ["--no-section-gc"])
    output = result.stdout + chr(10) + result.stderr
    if result.returncode != 0:
        print(output)
        print("FAIL: building at -Os --no-section-gc did not exit 0")
        return 1
    for line in running_lines(output):
        if ("/Yc" in line or "/Yu" in line) and any(flag in line.split() for flag in ("/Gy", "/Gw")):
            print(line)
            print("FAIL: /Gy or /Gw on a compile with --no-section-gc (the PCH and the objects must agree)")
            return 1
    return 0


def check_msvc_object_optimized(args, source: Path, workdir: Path, out: Path) -> int:
    """The module's object, disassembled: at -Os the helper `total` is inlined into `__main__`, which an unoptimized
    (/Od) object never does, so no call to it may remain."""
    import subprocess
    objects = [p for p in sorted(out.rglob("__init__.o*")) if p.parent.name == "main" and p.suffix in (".o", ".obj")]
    if not objects:
        print("FAIL: no object file found to disassemble")
        return 1
    asm = subprocess.run([find_dumpbin() or "dumpbin", "/nologo", "/disasm", str(objects[0])], capture_output=True,
                         text=True, encoding="utf-8", errors="replace").stdout
    calls = [line for line in asm.splitlines() if "call" in line.split() and "natpy_print" in line]
    if not calls:
        print(f"FAIL: no call to natpy_print in the disassembly of {objects[0]}; the check would prove nothing")
        return 1
    to_total = [line for line in asm.splitlines() if "call" in line.split() and "total@" in line]
    if to_total:
        print(chr(10).join(to_total))
        print(f"FAIL: {objects[0]} looks unoptimized: __main__ still calls total, which -Os inlines")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
