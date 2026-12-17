#!/usr/bin/env python3
"""The stdlib's Xbox recipes, compiled by clang-cl, end to end (project-config.md §12.3, project-layout.md §4): what a
game does with the published wheels.

For each console the stdlib payload wheel is built from the stdlib project (`--variant xbox-series-os-lto`,
`xbox-one-os`), installed with the stdlib umbrella into a virtual environment, and a program on the recipe
(`recipe = "natpy-stdlib:xbox-series"`) links against it. The program is then read, never run (running needs a
devkit): `llvm-objdump -p` shows that it imports none of the libraries the recipe withholds (`/NODEFAULTLIB`), and
`llvm-objdump -d` that Xbox Series code uses AVX2 (`-march=znver2`) and that no code natpy compiled for Xbox One (the
game's objects, the stdlib payload's archive) does (`-march=btver2`). The Xbox One program itself may hold AVX2: the
MSVC STL's vectorized algorithms, linked from its import library, pick it only on a processor that reports it.

Runs with `--windows-toolchain clang-cl` on a Windows machine with the GDK (`GXDKLatest`); skipped otherwise.

    python3 tests/harness/test_clangcl_xbox_e2e.py --natpy build/natpy --windows-toolchain clang-cl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle_e2e_common import (REPO_ROOT, add_common_args, clang_cl_cxx, discard_short_work_directory,  # noqa: E402
                               reset_workdir, run_cmd, short_work_directory)

TAG = "test_clangcl_xbox_e2e"
STDLIB_PROJECT = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"
# The stdlib payload's deepest files sit about 150 characters below the work directory.
WORK_DIRECTORY_DEPTH = 170

# (console, stdlib variant, the program's flavor keys, whether its code may use AVX2)
CONSOLES = (
    ("xbox-series", "xbox-series-os-lto", 'optimize = "s"\nlto = true\n', True),
    ("xbox-one", "xbox-one-os", 'optimize = "s"\n', False),
)

# A reduction over contiguous 32-bit integers, which Clang vectorizes at -Os (on ymm registers with AVX2), and enough
# of the stdlib to link most of the runtime.
PROGRAM = '''\
import cython
from cython.libc.stdint import int32_t
from cython.libcpp import vector


def mix(n: int) -> int:
    values: vector[int32_t] = vector[int32_t]()
    for i in range(n):
        values.push_back(i * 3)
    data: cython.pointer[int32_t] = values.data()
    count: cython.int = values.size()
    total: int32_t = 0
    for i in range(count):
        total += data[i] * 7 + (data[i] >> 3)
    return total


def __main__() -> int:
    words = ",".join(str(i) for i in range(10))
    print(mix(1000), len(words))
    return 0
'''

# Instructions only AVX2 has: integer arithmetic on ymm registers and the AVX2-only shuffles, broadcasts and gathers.
AVX2_ONLY = re.compile(
    r"\b(vp(add|sub|mul|and|or|xor|cmp|max|min|sll|srl|sra|shuf|unpck|abs|sign|madd|blend|alignr|pack)\w*\s[^\n]*ymm"
    r"|vinserti128|vextracti128|vperm2i128|vpermq|vpermd|vpbroadcast\w+|vpsllv\w|vpsrlv\w|vpsrav\w|v?p?gather\w*)",
    re.IGNORECASE,
)


def install_wheel(wheel: Path, venv: Path) -> None:
    """Extracts a wheel's `<name>.data/data/` tree over `venv`, which is what uv does for the data scheme."""
    with zipfile.ZipFile(wheel) as zf:
        for info in zf.infolist():
            parts = info.filename.split("/", 2)
            if len(parts) == 3 and parts[0].endswith(".data") and parts[1] == "data" and parts[2]:
                destination = venv / parts[2]
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(zf.read(info))


def withheld_libraries() -> set[str]:
    """The DLL names the Xbox recipes withhold with `/NODEFAULTLIB`, read from the stdlib project."""
    recipes = tomllib.loads((STDLIB_PROJECT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["natpy"]["recipes"]
    flags = recipes["xbox-common"]["export-ldflags"]
    return {flag.split(":", 1)[1].lower() + ".dll" for flag in flags if "/NODEFAULTLIB:" in flag}


def fail(message: str, *details: str) -> int:
    for detail in details:
        if detail:
            print(detail[-6000:])
    print(f"FAIL: {message}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "clangcl_xbox")
    args = parser.parse_args()
    if sys.platform != "win32" or args.windows_toolchain != "clang-cl":
        print("SKIP: the Xbox recipes are built with --windows-toolchain clang-cl on Windows")
        return 0
    if not os.environ.get("GXDKLatest"):
        print("SKIP: GXDKLatest is not set: the GDK is not installed")
        return 0
    objdump = Path(clang_cl_cxx()).with_name("llvm-objdump.exe")
    if not objdump.is_file():
        print(f"SKIP: no {objdump}: Visual Studio has no C++ Clang Compiler for Windows")
        return 0

    requested = Path(args.workdir)
    work = reset_workdir(short_work_directory(requested, WORK_DIRECTORY_DEPTH))
    natpy = args.natpy
    venv = work / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text(f"home = {Path(sys.executable).parent}\ninclude-system-site-packages = false\n",
                                     encoding="utf-8")

    # The umbrella (the recipes) and each console's payload, as `uv sync --extra <console>` would install them.
    wheels = work / "wheels"
    built = run_cmd([natpy, "--project", str(STDLIB_PROJECT), "--emit", "umbrella-wheel", "-o", str(wheels)], TAG)
    if built.returncode != 0:
        return fail("--emit umbrella-wheel of the stdlib project", built.stdout, built.stderr)
    for _console, variant, _flavor, _avx2 in CONSOLES:
        built = run_cmd([natpy, "--project", str(STDLIB_PROJECT), "--variant", variant, "--emit", "wheel",
                         "-o", str(wheels)], TAG)
        if built.returncode != 0:
            return fail(f"building the stdlib payload {variant}", built.stdout, built.stderr)
    for wheel in sorted(wheels.glob("natpy_stdlib*.whl")):
        install_wheel(wheel, venv)

    project = work / "game"
    (project / "src").mkdir(parents=True)
    (project / "src" / "game_main.py").write_text(PROGRAM, encoding="utf-8")
    variants = "".join(f'\n[tool.natpy.variants.{console}]\nrecipe = "natpy-stdlib:{console}"\n{flavor}'
                       for console, _variant, flavor, _avx2 in CONSOLES)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "natpy-e2e-xbox"\nversion = "0.1.0"\n\n[tool.natpy]\nmain = "game_main"\n' + variants,
        encoding="utf-8")
    listing = run_cmd([natpy, "--project", str(project), "--venv", str(venv), "--list-variants"], TAG)
    if listing.returncode != 0:
        return fail("--list-variants of the game", listing.stdout, listing.stderr)
    outputs = {v["name"]: project / v["output"] for v in json.loads(listing.stdout)["variants"]}

    withheld = withheld_libraries()
    report = []
    for console, _variant, _flavor, avx2 in CONSOLES:
        built = run_cmd([natpy, "--project", str(project), "--variant", console, "--venv", str(venv), "-v"], TAG)
        if built.returncode != 0:
            return fail(f"building the game for {console}", built.stdout, built.stderr)
        march = "-march=znver2" if avx2 else "-march=btver2"
        if march not in built.stdout + built.stderr:
            return fail(f"the {console} compiles do not pass {march}", built.stdout, built.stderr)
        program = next((p for p in (outputs[console], Path(str(outputs[console]) + ".exe")) if p.is_file()), None)
        if program is None:
            return fail(f"no program at {outputs[console]}")

        headers = subprocess.run([str(objdump), "-p", str(program)], capture_output=True, text=True, errors="replace")
        imported = {m.lower() for m in re.findall(r"DLL Name:\s*(\S+)", headers.stdout)}
        if headers.returncode != 0 or not imported:
            return fail(f"llvm-objdump -p {program.name} listed no imports", headers.stdout, headers.stderr)
        forbidden = sorted(imported & withheld)
        if forbidden:
            return fail(f"the {console} program imports libraries the recipe withholds: {forbidden} "
                        f"(of {sorted(imported)})")
        if "subsystem" in headers.stdout.lower() and not re.search(r"Subsystem\s+0*2\b", headers.stdout):
            return fail(f"the {console} program is not a GUI-subsystem executable", headers.stdout)

        # Series is built with LTO, whose objects are bitcode: its program is read. One's objects are machine code.
        if avx2:
            disassembled = [program]
        else:
            payload = sorted(venv.glob(f"lib/natpy/bundles/{console}/*.natpylib/lib/{console}/gc/natpy_stdlib.lib"))
            built = project / "build" / "natpy" / console
            objects = sorted(p for p in built.rglob("*") if p.suffix in (".o", ".obj"))
            if not payload or not objects:
                return fail(f"no stdlib archive ({payload}) or game object ({objects[:3]}) for {console}")
            disassembled = payload + objects
        code = subprocess.run([str(objdump), "-d", "--no-show-raw-insn", *map(str, disassembled)], capture_output=True,
                              text=True, errors="replace")
        if code.returncode != 0:
            return fail(f"llvm-objdump -d {[p.name for p in disassembled]}", code.stderr)
        avx2_lines = [line.strip() for line in code.stdout.splitlines() if AVX2_ONLY.search(line)]
        if avx2 and not avx2_lines:
            return fail(f"no AVX2 instruction in the {console} program: -march=znver2 did not reach its code")
        if not avx2 and avx2_lines:
            return fail(f"AVX2 instructions in the code natpy compiled for {console}, which Xbox One cannot run: "
                        f"{avx2_lines[:5]}")
        report.append(f"{console}: imports {len(imported)} libraries, none withheld; "
                      f"{len(avx2_lines)} AVX2 instructions")

    discard_short_work_directory(requested, work)
    print("PASS: " + "; ".join(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
