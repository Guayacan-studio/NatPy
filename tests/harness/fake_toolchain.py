#!/usr/bin/env python3
"""A stand-in for a C++ compiler, a linker, an archiver and ccache, for the scripts that test how natpy drives one: installed
under the name of the tool it plays (`cl`, `g++`, `clang++`, `ar`, `ccache`), it answers a version query as that tool
does, writes the files its command line asks for, and appends the command to a log.

As a module: `install(directory, name)` creates the tool, `commands(log)` reads the log. The environment of a natpy run
decides the rest:
    FAKE_TOOL_LOG    the file each command line is appended to, one JSON array per line
    FAKE_TOOL_FAIL   a text; a command with an argument that contains it fails with exit code 9
    FAKE_TOOL_RACE   a text; a command with an argument that contains it fails as well, after another build wrote the file
                     that natpy will rename its `-o` to
    FAKE_TOOL_QUIET  a text; a command with an argument that contains it succeeds and writes nothing
    FAKE_TOOL_SPARE  a text; a compile of a source whose path contains it writes its dependency list but no object
    FAKE_TOOL_DEP    a file every compile claims to have read
    FAKE_CCACHE      the version line of the stand-in ccache, which runs the command it wraps; unset, it is one too old
                     for natpy to use, which also hides a real one further down PATH
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

BANNERS = {
    "cl": "Microsoft (R) C/C++ Optimizing Compiler Version 19.44.35228 for x64",
    "g++": "g++ (Fake 14.1.0) 14.1.0",
    "clang++": "clang version 20.1.0",
}


def install(directory: Path, name: str) -> Path:
    """The path of a new executable `directory/name`."""
    directory.mkdir(parents=True, exist_ok=True)
    tool = directory / name
    tool.write_text(f"#!{sys.executable}\n" + Path(__file__).read_text(encoding="utf-8").split("\n", 1)[1],
                    encoding="utf-8")
    tool.chmod(0o755)
    return tool


def commands(log: Path) -> list[list[str]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []


def write(path: str, args: list[str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("made by " + " ".join(args), encoding="utf-8")


def after(args: list[str], flag: str) -> str | None:
    """The argument that follows `flag`."""
    return args[args.index(flag) + 1] if flag in args else None


def glued(args: list[str], *prefixes: str) -> str | None:
    """The rest of the first argument that begins with one of `prefixes`."""
    return next((a[len(p):] for a in args for p in prefixes if a.startswith(p) and len(a) > len(p)), None)


def source_of(args: list[str]) -> str:
    return next((a for a in args if a.endswith((".cpp", ".c", ".h", ".mm", ".m")) and not a.startswith(("-", "/F", "/Y"))
                 and Path(a).is_file()), "")


def play_cl(args: list[str]) -> None:
    if (pch := glued(args, "/Fp")) and glued(args, "/Yc"):
        write(pch, args)
    if obj := glued(args, "/Fo"):
        write(obj, args)
    if deps := after(args, "/sourceDependencies"):
        source = str(Path(source_of(args)).resolve())
        Path(deps).write_text(json.dumps({"Version": "1.2", "Data": {"Source": source, "Includes": [source]}}),
                              encoding="utf-8")
    if out := glued(args, "/Fe"):
        write(out if Path(out).suffix else out + ".exe", args)  # as link.exe names a program
        for flag in ("/IMPLIB:", "/PDB:"):
            if beside := glued(args, flag):
                write(beside, args)


def play_gnu(args: list[str]) -> None:
    source = source_of(args)
    out = after(args, "-o")
    if "c++-header" in args and out is None:  # GCC names a precompiled header itself
        out = source + ".gch"
    spare = os.environ.get("FAKE_TOOL_SPARE")
    if out and not (spare and spare in source):
        write(out, args)
    if deps := after(args, "-MF"):
        Path(deps).write_text(f"{out}: {source} {os.environ.get('FAKE_TOOL_DEP', '')}\n", encoding="utf-8")


def main() -> int:
    name, args = Path(sys.argv[0]).name, sys.argv[1:]
    if name == "ccache" and args == ["--version"]:
        print(os.environ.get("FAKE_CCACHE", "ccache version 3.0"))
        return 0
    if name in BANNERS and (not args or args == ["--version"]):
        print(BANNERS[name])
        return 0
    if log := os.environ.get("FAKE_TOOL_LOG"):
        with open(log, "a", encoding="utf-8") as stream:
            stream.write(json.dumps([name, *args]) + "\n")
    fail, quiet = os.environ.get("FAKE_TOOL_FAIL"), os.environ.get("FAKE_TOOL_QUIET")
    race = os.environ.get("FAKE_TOOL_RACE")
    if race and any(race in a for a in args):
        write(re.sub(r"\.\d+-\d+-\d+\.tmp$", "", after(args, "-o") or ""), args)
        return 9
    if fail and any(fail in a for a in args):
        print(f"{name}: fake failure of {fail}")
        return 9
    if quiet and any(quiet in a for a in args):
        return 0
    if name == "ccache":  # its configuration comes first: KEY=VALUE... command
        command = next(i for i, a in enumerate(args) if "=" not in a)
        return subprocess.run(args[command:], check=False).returncode
    if name == "cl":
        play_cl(args)
    elif name == "ar":
        write(args[1], args)
    else:
        play_gnu(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
