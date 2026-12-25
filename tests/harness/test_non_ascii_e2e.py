#!/usr/bin/env python3
"""Non-ASCII text in paths and in source, end to end.

natpy keeps every narrow string in UTF-8, and on Windows its executable declares UTF-8 as the process's active code
page (docs/04-compiler-internals/project-layout.md section 4), so a path naming characters outside the system's ANSI
code page reaches it intact. Every check works under one directory named with an accented Latin word and a CJK one,
which no single-byte ANSI code page can spell, and prints one `PASS <n>` / `FAIL <n>: reason` line:

  1. classic mode, invoked as `natpy -I <dir> <dir>`: three modules -- one in a package, one declaring the Latin-1
     source encoding -- build with their emitted C++, precompiled header, objects and executable all under the
     directory, and the program prints non-ASCII text
  2. `--check --error-format json` of a file outside every source root: the diagnostic names the file by its absolute
     path, in UTF-8
  3. source text the parser reports instead of crashing on: a lone surrogate in a str literal checks clean; a
     truncated hex escape and a declared encoding the parser cannot decode are parse errors with CPython's message
     (the latter without a position)
  4. project mode: tests/multi/project_app (native C and C++ sources, an include directory) copied under the
     directory, built through `--project` and run
  5. `--color` (cli.md): `on` styles a diagnostic and the `-v` log with ANSI color and emoji (UTF-8 through a pipe,
     the location still first), and so does `FORCE_COLOR` or `CLICOLOR_FORCE` under `auto`; a pipe under `auto`,
     `--color off`, `NO_COLOR`, `TERM=dumb` and `--error-format json|msvc` are plain; a usage error follows the
     `--color` before it; project mode hands `--color off` to its child builds (whose `-v` log would otherwise
     follow `FORCE_COLOR`) on their command line, never in the replayable `natpy.rsp`

Usage:
    python3 tests/harness/test_non_ascii_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, host_target, norm_name, reset_workdir, run_binary,
                               short_work_directory, discard_short_work_directory, toolchain_flag)

TAG = "test_non_ascii_e2e"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "non-ascii-e2e"
PROJECT_APP = REPO_ROOT / "tests" / "multi" / "project_app"
PROJECT_APP_OUTPUT = "41/100/1"  # variant alpha (tests/multi/project_app/pyproject.toml)

NANDU = "\N{LATIN SMALL LETTER N WITH TILDE}and\N{LATIN SMALL LETTER U WITH ACUTE}"
ANO = "a\N{LATIN SMALL LETTER N WITH TILDE}o"
DIRECTORY_NAME = NANDU + "-\N{CJK UNIFIED IDEOGRAPH-4E2D}\N{CJK UNIFIED IDEOGRAPH-6587}"
BACKSLASH = "\\"

BUILD_TIMEOUT_SECONDS = 2400  # one natpy invocation

# The deepest files below the work directory are check 4's objects (`<directory>/app/build/natpy/alpha/gc/...`), about
# 70 characters down; the margin covers longer object names of other toolchains (short_work_directory).
WORK_DIRECTORY_DEPTH = 90


class CheckFailure(Exception):
    pass


def run(cmd: list, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    cmd = [str(part) for part in cmd]
    print(f"[{TAG}] running: " + " ".join(cmd), flush=True)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                              timeout=BUILD_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise CheckFailure(f"timed out after {BUILD_TIMEOUT_SECONDS}s: {' '.join(cmd)}") from None


def expect(condition: bool, message: str, proc: subprocess.CompletedProcess | None = None) -> None:
    if condition:
        return
    if proc is not None:
        for label, text in (("stdout", proc.stdout), ("stderr", proc.stderr)):
            if text and text.strip():
                print(f"--- {label} ---\n{text[-6000:]}")
    raise CheckFailure(message)


def write(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding=encoding, newline="\n") as handle:
        handle.write(text)


def same_path(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def diagnostics_of(proc: subprocess.CompletedProcess) -> list[dict]:
    """The JSON diagnostics of an `--error-format json` run (one document per line; the timing record has no
    severity)."""
    found = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            document = json.loads(line)
            if "severity" in document:
                found.append(document)
    return found


def check_1_classic(args, root: Path) -> str:
    src = root / "src"
    write(src / "main.py",
          "from latin import word\n"
          "from pkg.helper import greet\n"
          "\n"
          "\n"
          "def __main__() -> int:\n"
          f'    print(greet("{NANDU}"))\n'
          '    print(word() + " " + str(len(word())))\n'
          "    return 0\n")
    write(src / "pkg" / "__init__.py", "")
    write(src / "pkg" / "helper.py",
          "def greet(name: str) -> str:\n"
          '    return "hola " + name + " " + str(len(name))\n')
    write(src / "latin.py",
          "# -*- coding: latin-1 -*-\n"
          "def word() -> str:\n"
          f'    return "{ANO}"\n', encoding="latin-1")

    out = root / "out"
    exe = root / "bin" / ("prog.exe" if os.name == "nt" else "prog")
    exe.parent.mkdir()
    build = run([args.natpy, *toolchain_flag(args), "-I", src, "-o", exe, "--out-dir", out,
                 "--cache-dir", root / "cache", "--main", "main", src])
    expect(build.returncode == 0, f"the build exited {build.returncode}", build)
    expect((out / "main" / "__init__.cpp").is_file(), f"no emitted {out / 'main' / '__init__.cpp'}", build)
    expect(exe.is_file(), f"no executable at {exe}", build)

    program = run_binary(exe)
    expected = f"hola {NANDU} 5\n{ANO} 3\n"
    expect(program.returncode == 0 and program.stdout == expected,
           f"the program exited {program.returncode} printing {program.stdout!r}, expected {expected!r}", program)
    return "a package and a Latin-1 module built and ran under the directory"


def check_2_json_path(args, root: Path) -> str:
    bad = root / "loose" / "bad.py"
    write(bad, "def f() -> int:\n    return \"text\"\n")
    proc = run([args.natpy, *toolchain_flag(args), "--check", "--error-format", "json", bad])
    expect(proc.returncode != 0, "a function returning str for int checked clean", proc)
    errors = [d for d in diagnostics_of(proc) if d.get("severity") == "error"]
    expect(bool(errors), "no error diagnostic in the JSON output", proc)
    expect(any(same_path(d.get("file", ""), bad) for d in errors),
           f"no diagnostic names {bad}; files: {sorted(d.get('file', '') for d in errors)}", proc)
    return "the JSON diagnostic names the file by its absolute path"


def check_3_source_text(args, root: Path) -> str:
    cases = [
        # (module, source, expected message fragment or None for a clean check, whether the error has a line)
        ("surrogate", f's: str = "{BACKSLASH}ud800"\n', None, False),
        ("truncated", f's: str = "{BACKSLASH}x4"\n', f"truncated {BACKSLASH}xXX escape", True),
        ("cp1252", "# -*- coding: cp1252 -*-\nx: int = 1\n", "unknown encoding: cp1252", False),
    ]
    # Both AST bridges ignore a parser warning and report an exception that is no SyntaxError by its type.
    for bridge in ("native", "python"):
        for module, source, returncode, fragment in (
            ("warns", f's: str = "{BACKSLASH}d"\nn: int = 1if True else 2\n', 0, ""),
            ("nested", "x: int = " + "-" * 20000 + "1\n", 1, "MemoryError"),
        ):
            path = root / "text" / f"{module}.py"
            write(path, source)
            proc = run([args.natpy, *toolchain_flag(args), "--check", "--ast-bridge", bridge, path])
            expect(proc.returncode == returncode, f"{module} ({bridge}): --check exited {proc.returncode}", proc)
            expect(fragment in proc.stdout + proc.stderr, f"{module} ({bridge}): no {fragment!r}", proc)

    if os.name != "nt" and os.geteuid() != 0:  # root reads every file
        check_identifier(args, root)
        check_bridge_failures(args, root)

    for module, source, fragment, has_line in cases:
        path = root / "text" / f"{module}.py"
        write(path, source)
        proc = run([args.natpy, *toolchain_flag(args), "--check", "--error-format", "json", path])
        if fragment is None:
            expect(proc.returncode == 0, f"{module}: --check exited {proc.returncode}", proc)
            continue
        expect(proc.returncode == 1, f"{module}: --check exited {proc.returncode}, expected 1", proc)
        errors = [d for d in diagnostics_of(proc) if d.get("severity") == "error"]
        matching = [d for d in errors if fragment in d.get("message", "")]
        expect(bool(matching), f"{module}: no error carrying {fragment!r}", proc)
        expect(("line" in matching[0]) == has_line,
               f"{module}: the error {'lacks' if has_line else 'has'} a line: {matching[0]}", proc)
    return "a lone surrogate checks clean; a truncated escape and an unknown encoding are parse errors"


def check_identifier(args, root: Path) -> None:
    """An identifier outside ASCII needs `unicodedata`, which only the host python3 has: the native bridge says so."""
    path = root / "identifier" / "names.py"
    write(path, "a\u00f1o: int = 1\n")
    for bridge, code, fragment in (("native", 1, "is read only with '--ast-bridge python'"), ("python", 0, "")):
        proc = run([args.natpy, "--check", "--ast-bridge", bridge, path])
        expect(proc.returncode == code and fragment in proc.stdout + proc.stderr, f"identifier ({bridge}): exit {proc.returncode}", proc)


def check_bridge_failures(args, root: Path) -> None:
    """A source that cannot be read and a host python3 that is missing or prints no AST are internal errors, not crashes."""
    path = root / "bridge" / "good.py"
    write(path, "x: int = 1\n")
    fake = root / "bridge" / "bin"
    write(fake / "python3", "#!/bin/sh\necho 'no JSON'\n")
    (fake / "python3").chmod(0o755)
    unreadable = root / "bridge" / "unreadable.py"
    write(unreadable, "x: int = 1\n")
    unreadable.chmod(0)
    for bridge, source, path_variable, fragment in (
        ("python", path, str(root / "bridge" / "none"), "python3"),
        ("python", path, os.pathsep.join([str(fake), "/usr/bin", "/bin"]), "json: invalid literal"),
        ("python", unreadable, os.environ.get("PATH", ""), "exited with status 2"),
        ("native", unreadable, os.environ.get("PATH", ""), "could not read"),
    ):
        proc = run([args.natpy, "--check", "--verbose", "--ast-bridge", bridge, source],
                   env=dict(os.environ, PATH=path_variable))
        text = proc.stdout + proc.stderr
        expect(proc.returncode == 1 and "the CPython AST bridge failed: " in text and fragment in text,
               f"{source.name} ({bridge}): exit {proc.returncode}, no {fragment!r}", proc)


def check_4_project(args, root: Path) -> str:
    app = root / "app"
    shutil.copytree(PROJECT_APP, app)
    target = host_target(args.windows_toolchain)
    pyproject = app / "pyproject.toml"
    write(pyproject, pyproject.read_text(encoding="utf-8")
          .replace("@HOST_TARGET@", target).replace("@HOST_EXTRA@", norm_name(target)))

    # Nothing outside the project decides what project mode finds (test_project_mode_e2e.py's clean_env).
    env = dict(os.environ)
    for name in ("SOURCE_DATE_EPOCH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(name, None)

    build = run([args.natpy, "--project", app, "--variant", "alpha", *toolchain_flag(args)], env=env)
    expect(build.returncode == 0, f"building variant alpha exited {build.returncode}", build)
    listing = run([args.natpy, "--project", app, "--list-variants", *toolchain_flag(args)], env=env)
    expect(listing.returncode == 0, f"--list-variants exited {listing.returncode}", listing)
    variants = {entry["name"]: entry for entry in json.loads(listing.stdout)["variants"]}
    expect("alpha" in variants, "--list-variants lists no variant alpha", listing)
    base = app / variants["alpha"]["output"]
    exe = next((p for p in (base, Path(str(base) + ".exe")) if p.is_file()), None)
    expect(exe is not None, f"the alpha binary was not written to {base}", build)

    program = run_binary(exe)
    expect(program.returncode == 0 and program.stdout.strip() == PROJECT_APP_OUTPUT,
           f"the alpha program exited {program.returncode} printing {program.stdout!r}", program)
    return "tests/multi/project_app built through --project and ran under the directory"


ESC = "\x1b"
SGR = re.compile("\x1b\\[[0-9;]*m")
ERROR_ICON = "\N{CROSS MARK}"
CHECK_ICON = "\N{LEFT-POINTING MAGNIFYING GLASS}"


def check_5_color(args, root: Path) -> str:
    bad = root / "color" / "bad.py"
    write(bad, "def f() -> int:\n    return \"text\"\n")
    env = dict(os.environ)
    for name in ("NO_COLOR", "CLICOLOR_FORCE", "FORCE_COLOR", "TERM",
                 "SOURCE_DATE_EPOCH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):  # as check 4
        env.pop(name, None)

    def natpy(*options: str, extra: dict[str, str] | None = None, code: int = 1) -> subprocess.CompletedProcess:
        proc = run([args.natpy, *toolchain_flag(args), *options], env={**env, **(extra or {})})
        expect(proc.returncode == code, f"{' '.join(options)} exited {proc.returncode}, expected {code}", proc)
        return proc

    def check(*options: str, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return natpy("--check", *options, str(bad), extra=extra)

    styled = check("--color", "on", "-v")
    expect(ESC in styled.stderr, "--color on printed no escape sequence", styled)
    expect(ERROR_ICON in styled.stderr and CHECK_ICON in styled.stderr, "--color on printed no emoji", styled)
    plain = SGR.sub("", styled.stderr)
    heads = [line.split(f" {ERROR_ICON} error:")[0] for line in plain.splitlines() if f"{ERROR_ICON} error:" in line]
    located = [re.fullmatch(r"(.*):2:\d+:", head) for head in heads]
    expect(any(match is not None and same_path(match.group(1), bad) for match in located),
           f"no styled diagnostic starts with {bad}:2:<col>: {heads}", styled)
    for forcing in ("FORCE_COLOR", "CLICOLOR_FORCE"):
        expect(ESC in check(extra={forcing: "1"}).stderr, f"{forcing}=1 did not style a pipe")

    for options, extra, label in ((("-v",), None, "a pipe under auto"),
                                  (("--color", "off", "-v"), {"FORCE_COLOR": "1"}, "--color off"),
                                  (("-v",), {"NO_COLOR": "1", "FORCE_COLOR": "1"}, "NO_COLOR"),
                                  (("-v",), {"TERM": "dumb"}, "TERM=dumb"),
                                  (("--color", "on", "-v", "--error-format", "msvc"), None, "--error-format msvc")):
        proc = check(*options, extra=extra)
        expect(ESC not in proc.stderr and ERROR_ICON not in proc.stderr, f"{label} was styled", proc)
    json_run = check("--color", "on", "-v", "--error-format", "json")
    expect(ESC not in json_run.stdout + json_run.stderr and bool(diagnostics_of(json_run)),
           "--error-format json was styled", json_run)

    # A usage error follows the --color before it.
    usage_on = natpy("--color", "on", "-O", "9", code=2)
    usage_off = natpy("--color", "off", "-O", "9", extra={"FORCE_COLOR": "1"}, code=2)
    expect(ESC in usage_on.stderr and ESC not in usage_off.stderr, "a usage error ignored --color", usage_off)

    # Project mode: --color off reaches the child builds, whose -v log FORCE_COLOR would otherwise style.
    app = root / "app"
    expect(app.is_dir(), f"check 4 left no project at {app}")
    project = natpy("--project", str(app), "--variant", "alpha", "--color", "off", "-v", *toolchain_flag(args),
                    extra={"FORCE_COLOR": "1"}, code=0)
    expect("S7:" in project.stderr, "the child builds printed no -v log", project)
    expect(ESC not in project.stderr, "a child build ignored --color off", project)
    rsps = list(app.rglob("natpy.rsp"))
    expect(bool(rsps), f"no natpy.rsp under {app}", project)
    expect(all("--color" not in rsp.read_text(encoding="utf-8") for rsp in rsps), "--color is in a natpy.rsp", project)
    return ("--color on, FORCE_COLOR and CLICOLOR_FORCE style the output; auto through a pipe, off, NO_COLOR, "
            "TERM=dumb and the machine formats stay plain; usage errors and child builds follow --color")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    for name in ("natpy", "cxx", "ar"):  # a relative path names a file, a bare name is left to PATH
        value = getattr(args, name, None)
        if value and os.path.isfile(value):
            setattr(args, name, os.path.abspath(value))
    requested = Path(os.path.abspath(args.workdir))
    workdir = reset_workdir(short_work_directory(requested, WORK_DIRECTORY_DEPTH))
    root = workdir / DIRECTORY_NAME
    root.mkdir()

    failures = 0
    checks = (check_1_classic, check_2_json_path, check_3_source_text, check_4_project, check_5_color)
    try:
        for number, check in enumerate(checks, 1):
            try:
                print(f"PASS {number}: {check(args, root)}", flush=True)
            except CheckFailure as failure:
                failures += 1
                print(f"FAIL {number}: {failure}", flush=True)
            except Exception:  # noqa: BLE001 -- a broken check reports and the others still run
                failures += 1
                traceback.print_exc()
                print(f"FAIL {number}: unexpected exception", flush=True)
    finally:
        discard_short_work_directory(requested, workdir)
    if failures:
        print(f"FAIL: {failures} non-ASCII check(s) failed")
        return 1
    print("PASS: non-ASCII paths and source text (classic mode, JSON diagnostics, parser errors, project mode, color)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
