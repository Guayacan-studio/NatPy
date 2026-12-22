#!/usr/bin/env python3
"""Checks the wheels of a release the way a user meets them: installs `natpy-compiler` with one stdlib target into a
fresh virtual environment, offline, from a directory of wheels, and builds and runs a program with every flavor.

    python tools/check_installed_wheels.py --wheels release --version v1.26.0rc1 --extra macos-universal

Needs `uv` and the target's C++ compiler (`clang++`) on PATH. Nothing of this repository is on the program's way: the
working directory is a temporary one, and natpy finds its headers and stdlib in the environment.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROGRAM = '''\
import zlib


def __main__() -> int:
    words = {"a": 1, "b": 2}
    data = zlib.compress(b"natpy" * 100)
    print(sum(words.values()), len(zlib.decompress(data)))
    return 0
'''
EXPECTED = "3 500"
FLAVORS = (("o0", ["-O0"]), ("o3-lto", ["-O3", "-flto"]), ("os", ["-Os"]), ("os-lto", ["-Os", "-flto"]))


def run(command: list[str], cwd: Path, env: dict[str, str]) -> str:
    print("+", " ".join(command), flush=True)
    result = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE, encoding="utf-8")
    if result.returncode != 0:
        raise SystemExit(f"{result.stdout}\nerror: exit code {result.returncode}")
    return result.stdout


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--wheels", required=True, type=Path, help="a directory that holds the wheels, at any depth")
    parser.add_argument("--version", required=True, help="the release's tag")
    parser.add_argument("--extra", required=True, help="the stdlib target of this machine (macos-universal)")
    args = parser.parse_args()

    env = {name: value for name, value in os.environ.items() if not name.startswith("NATPY_") and name != "VIRTUAL_ENV"}
    directories = sorted({wheel.resolve().parent for wheel in args.wheels.rglob("*.whl")})
    find_links = [option for directory in directories for option in ("--find-links", str(directory))]
    with tempfile.TemporaryDirectory(prefix="natpy-wheels-") as scratch:
        work = Path(scratch).resolve()
        venv = work / "venv"
        run(["uv", "venv", "--python", sys.executable, str(venv)], work, env)
        requirement = f"natpy-compiler[{args.extra}]=={args.version.removeprefix('v')}"
        run(["uv", "pip", "install", "--python", str(venv), "--no-index", *find_links, requirement], work, env)

        windows = os.name == "nt"
        natpy = venv / ("Scripts/natpy.exe" if windows else "bin/natpy")
        print(run([str(natpy), "--version"], work, env).strip())
        (work / "hello.py").write_text(PROGRAM, encoding="utf-8")
        for flavor, options in FLAVORS:
            for linkage in ("static", "shared"):
                directory = work / f"{flavor}-{linkage}"
                directory.mkdir()
                program = directory / ("hello.exe" if windows else "hello")
                run([str(natpy), "hello.py", *options, "--linkage", linkage, "--out-dir", str(directory / "cpp"),
                     "-o", str(program)], work, env)
                printed = run([str(program)], work, env).strip()
                if printed != EXPECTED:
                    raise SystemExit(f"error: the {flavor} {linkage} program printed {printed!r}, not {EXPECTED!r}")
    print("PASS: every flavor, static and shared, builds and runs from the installed wheels")
    return 0


if __name__ == "__main__":
    sys.exit(main())
