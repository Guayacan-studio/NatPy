#!/usr/bin/env python3
"""Project mode end to end (docs/04-compiler-internals/project-config.md, wheel-distribution.md): `pyproject.toml`
variants built through `natpy --project`, payload and umbrella wheels, and libraries consumed from a venv-shaped
tree of installed wheels.

One aggregated script over tests/multi/project_{app,lib_a,lib_b,consumer}/ (copied to the work directory with
@HOST_TARGET@ replaced by the host triple natpy uses, since the tree's stdlib has only the host slot; the harness's
--mode-flags and toolchain flags are appended to every project-mode invocation as command-line overrides so every
variant uses the stdlib flavor the tree ships). Checks, one `PASS <n>` / `SKIP <n>` / `FAIL <n>: reason` line each:

   1. app variants alpha (gc) and beta (inherits alpha, no_gc, another define): native C, C++ and include directory
      reached through cpp-glue; output 41/100/1 and 41/200/2
   2. the --list-variants document (project-config.md section 8), also through discovery from a subdirectory
   3. a misspelled key: exit 2, `pyproject.toml:2:1`, JSON stage "config"
   4. usage errors: --project with an input, several variants and no default, a wheel emit of a binary variant
   5. library A: payload and umbrella wheels (names, RECORD, METADATA, layout, manifest, marker, determinism), with
      the umbrella's docs and assets (the readme included) and the payload's own docs
   6. a fake virtual environment made by extracting the wheels' .data/data/ trees (what uv does); `--list-docs` and
      `--list-docs-json` over it, natpy's own docs when its install prefix has them, exit 2 with no environment
   7. library B built against A through --venv: target extras on its dependency, manifest dependencies
   8. classic `--emit library --target <label> --lib A` exits 0 (dependencies load interface-only)
   9. consumer build with -v: B's archive before A's on the link line, A's expanded export flag, the binary runs;
      the virtual environment is also found through UV_PROJECT_ENVIRONMENT
  10. export variable undefined: exit 2 naming it
  11. a target no payload serves: fails before compiling with the `D[<extra>]` hint
  12. a real `uv venv` + `uv pip install --no-index --find-links` round trip, then a consumer build (needs uv); the docs
      and assets land in the environment
  13. --list-variants of runtime/python/natpy_stdlib
  14. macOS: Objective-C and Objective-C++ sources; Windows MSVC: a .m source is refused with exit 2
  15. a virtual environment whose file paths pass 260 characters: both bundles load, link and run
  16. real uv on a consumer with `[tool.uv] package = false`: `uv lock`, `uv sync --extra <target>`, then plain `natpy`
      in the project directory (needs uv)
  17. `env-script`: the script gets its argument, the environment it leaves reaches the child builds, a failing script
      is a config error
  18. file groups: the files a group selects (a .py module and a .c source) compile with the group's optimization and
      flags and without the precompiled header, the others keep the build's settings, and the program runs
  19. the version from git: `--lib-version git` / `version-source = "git"` on a library in a throwaway repository (untagged,
      tagged, dirty, past the tag, outside a repository, without git) and `--require-tag` passing only on the clean tag
  20. `natpy --check-lock`: a lock whose NatPy distributions are at the compiler's version passes, a stale payload fails at
      its line (human and JSON), a missing or non-TOML lock exits 2, and the uv.lock real uv wrote for check 16 passes
  21. flavor extras: the umbrella of a library with the flavors o0, o3-lto and os provides `<target>-<flavor>` extras that select
      one payload (and the stdlib's and the dependencies' extra of the same name); real uv installs only that payload; a
      consumer at a flavor its dependency does not publish stops before compiling; the payloads' docs of every flavor of
      a target coexist, and uninstalling one payload leaves the others' docs
  22. exported compile settings: library A exports a flag, a define and an include directory and library B overrides the
      define; the application reads them in a .c, a .cpp and a NatPy module with the variable expanded in its own environment,
      another value regenerates the precompiled header, an undefined variable exits 2 before any compile, absolute paths
      warn (or fail with --strict-exports), manifests are schema 3 only with compile exports
  23. `entry-name`: a C stub's `main` calls the generated `natpy_main` and the exit code is `__main__()`'s result
      (project and classic mode); no stub fails to link; invalid names exit 2; a library ignores the key with a warning
  24. published target recipes (project-config.md sections 4.9 and 12): library A's umbrella wheel carries the recipe
      file (flattened, deterministic) and lists the recipe in its marker; a project's own recipe reaches the build; an
      application with no target of its own builds on library A's recipe from the fake virtual environment
  25. a recipe that cannot be used: extras in the reference, an undeclared distribution, an unknown name, no or a damaged
      installation, an error inside the recipe file (exit 2 or 1, the way out in the message, positions in the file)
  26. the recipes of the stdlib: the umbrella natpy writes for runtime/python/natpy_stdlib carries exactly the published
      ones, none of a console; a consumer gets the target, extra and uv arguments of web and ios-arm64; the host's desktop
      recipe builds and runs; another natpy's recipes are refused
  27. `--emit-vcxproj` (visual-studio.md): the app's variants alpha, beta and delta as three configurations of one
      Visual Studio project (MSVC flags as MSBuild properties, unique objects, C source and file groups, absolute
      `#line` paths); with MSVC or clang-cl on Windows, msbuild builds each configuration (a ClangCL one with
      clang-cl) and the programs print what the classic builds print, the compile and link commands carry natpy's
      flags and none of MSBuild's defaults that differ, a body edit rebuilds in one pass and a new module asks for a
      reload
  28. `--emit-vcxproj` for the consoles: with MSVC or clang-cl on Windows and the GDK installed, the stdlib is built
      for both consoles (xbox-one and xbox-series, or with MSVC their -msvc templates), a game on copies of the stdlib's Xbox recipes
      becomes a project with Gaming.Xbox.XboxOne.x64 and Gaming.Xbox.Scarlett.x64 configurations, and msbuild builds
      both through the GDK's platforms (build only)
  30. stale bundles: a bundle of another version left in a backend's directory before the build is removed, and one that
      appears there while the child builds is not taken for the build's own

Usage:
    python3 tests/harness/test_project_mode_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import atexit
import base64
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import traceback
import zipfile
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, host_target, norm_name, recipe_tables, reset_workdir,
                               selected_part, short_work_directory, toolchain_flag, tree_stdlib_flavor)

TAG = "test_project_mode_e2e"
FIXTURES = REPO_ROOT / "tests" / "multi"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "project-mode-e2e"
STDLIB_PROJECT = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"

BUILD_TIMEOUT_SECONDS = 2400  # one natpy invocation
RUN_TIMEOUT_SECONDS = 200     # one compiled program

# The deepest files below the work directory are an installed bundle's archive (`uvp/cons/.venv/lib/natpy/bundles/
# <target>/<lib>-<version>+<flavor>.natpylib/lib/<target>/gc/<lib>.lib`) and uv's cache entry for a payload wheel,
# about 125 characters down (short_work_directory).
WORK_DIRECTORY_DEPTH = 125

# What the fixtures print (tests/multi/project_app, project_consumer).
APP_OUTPUT = {"alpha": "41/100/1", "beta": "41/200/2"}
GAMMA_OUTPUT = ["41/300/3", "objc/7/6"]
CONSUMER_OUTPUT = "2050"  # (1000 + 21) * 2 + 3 + 5: library A's C source, library B's C++ source, the application's C source

# The libraries of the chain consumer -> B -> A, as their pyproject.toml declare them.
LIB_A = {"key": "liba", "dist": "natpy-e2e-liba", "lib": "e2e_a", "version": "1.0.0",
         "module": "e2e_liba/core", "requires": [], "dependency_bundles": [],
         "export_flags": ["${NATPY_E2E_EXPORT_LDFLAG}"], "native_symbol": "e2e_liba_native_base",
         "export_ccflags": ["-DE2E_EXPORTED_CCFLAG=5"], "export_defines": ["E2E_EXPORTED_DEFINE=7"],
         "export_include_dirs": ["${NATPY_E2E_EXPORT_INC}"], "recipes": ["e2e-host"],
         "license": "MIT", "readme": "README.md", "author_email": "NatPy E2E <e2e@example.org>",
         # destination -> file in the project (project-config.md section 4.10)
         "docs": {"README.md": "README.md", "api/shapes.md": "docs/api/shapes.md", "guide.md": "docs/guide.md",
                  "img/logo.png": "docs/img/logo.png"},
         "assets": {"data/levels.txt": "assets/data/levels.txt"},
         "payload_docs": {"notes.md": "platform/notes.md"}, "payload_assets": {},
         "summary": "Project mode end-to-end fixture: library A, a library with a native C source"}
LIB_B = {"key": "libb", "dist": "natpy-e2e-libb", "lib": "e2e_b", "version": "1.0.0",
         "module": "e2e_libb/mid", "requires": ["natpy-e2e-liba>=1.0"],
         "dependency_bundles": [("e2e_a", "1.0.0")], "export_flags": [], "native_symbol": "e2e_libb_native_offset",
         "export_ccflags": [], "export_defines": ["E2E_EXPORTED_DEFINE=8"], "export_include_dirs": [], "recipes": [],
         "license": None, "readme": None, "author_email": None,
         "docs": {}, "assets": {}, "payload_docs": {}, "payload_assets": {},
         "summary": "Project mode end-to-end fixture: library B, a library that depends on library A"}

SOURCE_DATE_EPOCH_VALUE = "1700000000"  # 2023-11-14 UTC: the year is 2023 in every time zone


class CheckFailure(Exception):
    pass


class CheckSkipped(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------------
# Names (wheel-distribution.md section 3)
# ---------------------------------------------------------------------------------------------------------------

def wheel_escape(text: str) -> str:
    return norm_name(text).replace("-", "_")


def flavor_from_flags(flags: list[str]) -> str:
    """The flavor id (library-bundles.md section 4a.1) of -O/-flto flags; sanitizers are not used here."""
    optimize, lto = "0", False
    index = 0
    while index < len(flags):
        flag = flags[index]
        if flag == "-O" and index + 1 < len(flags):
            optimize = flags[index + 1]
            index += 1
        elif flag.startswith("-O") and len(flag) > 2:
            optimize = flag[2:]
        elif flag == "-flto":
            lto = True
        elif flag == "-fno-lto":
            lto = False
        index += 1
    return f"o{optimize}" + ("-lto" if lto else "")


def mode_flags_of_tree(natpy: str) -> str:
    """-O/-flto flags matching the stdlib flavor of the tree under test, for a run without --mode-flags."""
    try:
        flavor = tree_stdlib_flavor(natpy)
    except RuntimeError:
        return ""
    match = re.match(r"o([0-3sz])(-lto)?(?:-|$)", flavor)
    if match is None:
        return ""
    return f"-O{match.group(1)}" + (" -flto" if match.group(2) else "")


# ---------------------------------------------------------------------------------------------------------------
# File system and process helpers
# ---------------------------------------------------------------------------------------------------------------

def fs_path(path: Path | str) -> str:
    """The extended-length spelling on Windows: an installed bundle sits deep enough to pass 260 characters."""
    text = os.path.abspath(str(path))
    if os.name == "nt" and not text.startswith("\\\\?\\"):
        text = "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text
    return text


def fs_rmtree(path: Path) -> None:
    shutil.rmtree(fs_path(path), ignore_errors=True)


def list_files(root: Path) -> dict[str, Path]:
    """Every file under `root` by its `/`-separated relative path."""
    found: dict[str, Path] = {}
    base = fs_path(root)
    for directory, _, names in os.walk(base):
        for name in names:
            full = os.path.join(directory, name)
            found[os.path.relpath(full, base).replace(os.sep, "/")] = Path(full)
    return found


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(fs_path(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(cmd: list, tag: str = TAG, cwd: Path | None = None, env: dict | None = None, env_note: str = "",
        timeout: int = BUILD_TIMEOUT_SECONDS) -> subprocess.CompletedProcess:
    """Runs one command, echoing it as the other e2e scripts do (plus the directory and the environment it names)."""
    cmd = [str(part) for part in cmd]
    note = (f"    [cwd: {cwd}]" if cwd else "") + (f"    [env: {env_note}]" if env_note else "")
    print(f"[{tag}] running: " + " ".join(cmd) + note, flush=True)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=cwd, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CheckFailure(f"timed out after {timeout}s: {' '.join(cmd)}") from None


def run_program(path: Path) -> subprocess.CompletedProcess:
    return run([path], timeout=RUN_TIMEOUT_SECONDS)


def dump(proc: subprocess.CompletedProcess, limit: int = 6000) -> None:
    for label, text in (("stdout", proc.stdout), ("stderr", proc.stderr)):
        if text and text.strip():
            tail = text if len(text) <= limit else "... (truncated)\n" + text[-limit:]
            print(f"--- {label} ---\n{tail}")


def fail(message: str, proc: subprocess.CompletedProcess | None = None) -> None:
    if proc is not None:
        dump(proc)
    raise CheckFailure(message)


def expect(condition: bool, message: str, proc: subprocess.CompletedProcess | None = None) -> None:
    if not condition:
        fail(message, proc)


def expect_eq(actual, expected, what: str, proc: subprocess.CompletedProcess | None = None) -> None:
    if actual != expected:
        fail(f"{what}: expected {expected!r}, got {actual!r}", proc)


def combined(proc: subprocess.CompletedProcess) -> str:
    return (proc.stdout or "") + "\n" + (proc.stderr or "")


def clean_env() -> dict[str, str]:
    """The environment of every natpy run: none of the variables that change what project mode finds or writes."""
    env = dict(os.environ)
    for name in ("SOURCE_DATE_EPOCH", "NATPY_E2E_EXPORT_LDFLAG", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(name, None)
    return env


# ---------------------------------------------------------------------------------------------------------------
# Wheels
# ---------------------------------------------------------------------------------------------------------------

def parse_metadata(text: str) -> tuple[list[tuple[str, str]], str]:
    head, _, body = text.partition("\n\n")
    headers = []
    for line in head.split("\n"):
        if line:
            name, _, value = line.partition(": ")
            headers.append((name, value))
    return headers, body


def header_values(headers: list[tuple[str, str]], name: str) -> list[str]:
    return [value for key, value in headers if key == name]


def record_digest(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")


def verify_wheel_structure(zf: zipfile.ZipFile, dist_info: str, what: str) -> None:
    """Entry order, timestamps and RECORD of a wheel natpy wrote without SOURCE_DATE_EPOCH (wheel-distribution.md
    section 5)."""
    infos = zf.infolist()
    names = [info.filename for info in infos]
    expect(len(set(names)) == len(names), f"{what}: duplicate entries")
    expect(not any(name.endswith("/") for name in names), f"{what}: directory entries in the archive")
    payload = [name for name in names if not name.startswith(dist_info + "/")]
    meta = [name for name in names if name.startswith(dist_info + "/")]
    expect(payload == sorted(payload), f"{what}: payload entries are not sorted by path")
    expect(names == payload + meta, f"{what}: the .dist-info entries must come last")
    for required in ("METADATA", "WHEEL", "RECORD"):
        expect(f"{dist_info}/{required}" in meta, f"{what}: no {dist_info}/{required}")
    expect(meta[-1] == f"{dist_info}/RECORD", f"{what}: RECORD must be the last entry")
    stamps = {info.date_time for info in infos}
    expect(stamps == {(1980, 1, 1, 0, 0, 0)}, f"{what}: entry timestamps are {sorted(stamps)}, expected 1980-01-01")

    record_name = f"{dist_info}/RECORD"
    rows = list(csv.reader(io.StringIO(zf.read(record_name).decode("utf-8"), newline="")))
    expect(len(rows) > 1 and rows[-1] == [record_name, "", ""], f"{what}: RECORD must end with '{record_name},,'")
    by_path: dict[str, list[str]] = {}
    for row in rows:
        expect(len(row) == 3, f"{what}: RECORD row with {len(row)} fields: {row}")
        expect(row[0] not in by_path, f"{what}: RECORD lists {row[0]} twice")
        by_path[row[0]] = row
    expect_eq(sorted(by_path), sorted(names), f"{what}: RECORD paths against the archive entries")
    for name in names:
        if name == record_name:
            continue
        data = zf.read(name)
        row = by_path[name]
        expect_eq(row[1], "sha256=" + record_digest(data), f"{what}: RECORD digest of {name}")
        expect_eq(row[2], str(len(data)), f"{what}: RECORD size of {name}")


def install_wheel(wheel: Path, venv: Path) -> int:
    """Extracts a wheel's `<name>.data/data/` tree over `venv`, which is what uv does for the data scheme."""
    count = 0
    with zipfile.ZipFile(wheel) as zf:
        for info in zf.infolist():
            parts = info.filename.split("/", 2)
            if len(parts) != 3 or not parts[0].endswith(".data") or parts[1] != "data":
                continue
            relative = parts[2]
            if not relative or ".." in relative.split("/"):
                raise CheckFailure(f"{wheel.name}: unsafe data path {info.filename}")
            destination = fs_path(venv / relative)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with open(destination, "wb") as handle:
                handle.write(zf.read(info))
            count += 1
    return count


def write_stub_wheel(directory: Path, name: str, version: str, extras: list[str],
                     data: dict[str, bytes] | None = None) -> Path:
    """A metadata-only wheel: the natpy-stdlib umbrella the libraries' umbrellas require, without its payloads.
    `data` maps paths below `<name>.data/data/` to their bytes."""
    esc = wheel_escape(name)
    dist_info = f"{esc}-{version}.dist-info"
    metadata = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    metadata += [f"Provides-Extra: {extra}" for extra in extras]
    members = {
        **{f"{esc}-{version}.data/data/{path}": content for path, content in sorted((data or {}).items())},
        f"{dist_info}/METADATA": ("\n".join(metadata) + "\n").encode("utf-8"),
        f"{dist_info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: test_project_mode_e2e\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = "".join(f"{path},sha256={record_digest(data)},{len(data)}\n" for path, data in members.items())
    members[f"{dist_info}/RECORD"] = (record + f"{dist_info}/RECORD,,\n").encode("utf-8")
    directory.mkdir(parents=True, exist_ok=True)
    wheel = directory / f"{esc}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, data in members.items():
            zf.writestr(zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return wheel


# ---------------------------------------------------------------------------------------------------------------
# The run: the host, the work directory, the copied fixtures
# ---------------------------------------------------------------------------------------------------------------

def absolute_if_file(program: str) -> str:
    """A program given as a path relative to the invocation directory, made absolute: natpy runs with other working
    directories (a project's root), and a relative executable is looked up from the child's. Bare names are left to
    PATH."""
    exists = os.path.isfile(program) or (os.name == "nt" and os.path.isfile(program + ".exe"))
    return os.path.abspath(program) if exists else program


class Context:
    def __init__(self, args: argparse.Namespace) -> None:
        for name in ("natpy", "cxx", "ar"):
            if getattr(args, name, None):
                setattr(args, name, absolute_if_file(getattr(args, name)))
        self.args = args
        requested = Path(os.path.abspath(args.workdir))
        self.work = short_work_directory(requested, WORK_DIRECTORY_DEPTH)
        self.relocated_from = requested if self.work != requested else None
        self.dirs = {key: self.work / key for key in ("app", "liba", "libb", "cons", "rcons")}
        self.dist = self.work / "dist"
        self.venv = self.work / "venv"
        self.listings: dict[str, dict] = {}
        self.natpy_version = ""
        self.wheels_a: list[Path] = []  # library A's payload and umbrella wheels, for the fake venv
        self.wheels_b: list[Path] = []  # library B's

        # The triple natpy picks for `target = "host"` and for the stdlib slot of the tree under test.
        self.host_target = host_target(args.windows_toolchain)
        self.host_extra = norm_name(self.host_target)

        cxx_stem = Path(args.cxx).stem.lower() if args.cxx else ""
        # `cl_syntax`: natpy drives cl.exe; `msvc_abi`: cl.exe or clang-cl (the MSVC target's file names and CRT).
        self.cl_syntax = sys.platform == "win32" and (args.windows_toolchain == "msvc" or cxx_stem == "cl")
        self.clang_cl = sys.platform == "win32" and args.windows_toolchain == "clang-cl"
        self.msvc_abi = self.cl_syntax or self.clang_cl
        if self.cl_syntax:
            self.export_flag = "/NOLOGO"
        elif self.clang_cl:
            self.export_flag = "-Wl,/NOLOGO"
        elif sys.platform == "darwin":
            self.export_flag = "-Wl,-dead_strip"
        else:
            self.export_flag = "-Wl,--as-needed"

        if not args.mode_flags:
            args.mode_flags = mode_flags_of_tree(args.natpy)
        self.flags = toolchain_flag(args)
        self.flavor = flavor_from_flags(args.mode_flags.split())
        self.env = clean_env()
        # The include directory library A exports as `${NATPY_E2E_EXPORT_INC}`: every build that loads A's bundle
        # (also a library built against it) expands it from its own environment.
        self.export_inc = self.work / "export_inc"
        self.env["NATPY_E2E_EXPORT_INC"] = str(self.export_inc)

    def archive_name(self, lib: str) -> str:
        return f"{lib}.lib" if self.msvc_abi else f"lib{lib}.a"

    def natpy(self, *argv, cwd: Path | None = None, env: dict | None = None, env_note: str = "",
              flags: bool = True) -> subprocess.CompletedProcess:
        cmd = [self.args.natpy, *argv, *(self.flags if flags else [])]
        return run(cmd, cwd=cwd, env=self.env if env is None else env, env_note=env_note)

    def list_variants(self, project: Path | None, cwd: Path | None = None, flags: bool = True) -> dict:
        argv = ["--list-variants"] if project is None else ["--project", project, "--list-variants"]
        proc = self.natpy(*argv, cwd=cwd, flags=flags)
        expect(proc.returncode == 0, f"--list-variants exited {proc.returncode}", proc)
        try:
            return json.loads(proc.stdout)
        except ValueError as error:
            fail(f"--list-variants did not print one JSON document: {error}", proc)
        raise AssertionError("unreachable")

    def listing(self, key: str) -> dict:
        if key not in self.listings:
            self.listings[key] = self.list_variants(self.dirs[key])
            self.natpy_version = self.natpy_version or self.listings[key].get("natpy_version", "")
        return self.listings[key]

    def prepare_fixtures(self) -> None:
        """Copies the fixture projects, replacing the host placeholders of their pyproject.toml."""
        for key, fixture in (("app", "project_app"), ("liba", "project_lib_a"), ("libb", "project_lib_b"),
                             ("cons", "project_consumer"), ("rcons", "project_recipe_consumer")):
            shutil.copytree(FIXTURES / fixture, self.dirs[key])
            self.substitute(self.dirs[key] / "pyproject.toml")
        self.export_inc.mkdir(parents=True, exist_ok=True)
        (self.export_inc / "e2e_exported.h").write_text("#define E2E_EXPORTED_HEADER 1\n", encoding="utf-8", newline="\n")

    def substitute(self, pyproject: Path) -> None:
        text = pyproject.read_text(encoding="utf-8")
        text = text.replace("@HOST_TARGET@", self.host_target).replace("@HOST_EXTRA@", self.host_extra)
        with open(pyproject, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def locate_binary(self, key: str, variant: str, project: Path | None = None) -> Path:
        """The executable of a binary variant: its listed `output`, plus `.exe` where the toolchain adds it."""
        listed = {entry["name"]: entry for entry in self.listing(key)["variants"]}
        expect(variant in listed, f"{self.dirs[key].name}: --list-variants lists no variant {variant}")
        base = (project or self.dirs[key]) / listed[variant]["output"]
        for candidate in (base, Path(str(base) + ".exe")):
            if candidate.is_file():
                return candidate
        raise CheckFailure(f"the {variant} binary was not written to {base} (nor {base}.exe)")

    def bundle_in_venv(self, lib: str, version: str) -> Path:
        return (self.venv / "lib" / "natpy" / "bundles" / self.host_target /
                f"{lib}-{version}+{self.flavor}.natpylib")

    def consumer_env(self, with_export_flag: bool = True) -> dict[str, str]:
        env = dict(self.env)
        if with_export_flag:
            env["NATPY_E2E_EXPORT_LDFLAG"] = self.export_flag
        return env


# ---------------------------------------------------------------------------------------------------------------
# Check 1 -- the app's variants
# ---------------------------------------------------------------------------------------------------------------

def read_response_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def check_1_app_variants(ctx: Context) -> str:
    app = ctx.dirs["app"]
    tree = app / "build" / "natpy"
    for variant, backend, other in (("alpha", "gc", "no_gc"), ("beta", "no_gc", "gc")):
        proc = ctx.natpy("--project", app, "--variant", variant, cwd=ctx.work)
        expect(proc.returncode == 0, f"building variant {variant} exited {proc.returncode}", proc)
        expect((tree / variant / backend / "natpy.rsp").is_file(),
               f"no {tree / variant / backend / 'natpy.rsp'}: variant {variant} must build the {backend} backend", proc)
        expect(not (tree / variant / other).exists(), f"variant {variant} must not build the {other} backend")
        response = read_response_file(tree / variant / backend / "natpy.rsp")
        expect(("--no-gc" in response) == (backend == "no_gc"),
               f"the response file of variant {variant} must {'' if backend == 'no_gc' else 'not '}carry --no-gc")

        output = run_program(ctx.locate_binary("app", variant))
        expect(output.returncode == 0, f"variant {variant}: the program exited {output.returncode}", output)
        expect_eq(output.stdout.strip(), APP_OUTPUT[variant], f"variant {variant}: program output", output)
        expect(f"NATPY_E2E_VARIANT={APP_OUTPUT[variant].split('/')[-1]}" in response,
               f"the response file of variant {variant} does not carry its define")
    return "alpha (gc) printed 41/100/1, beta (inherits alpha, no_gc, another define) printed 41/200/2"


# ---------------------------------------------------------------------------------------------------------------
# Check 2 -- --list-variants
# ---------------------------------------------------------------------------------------------------------------

PEP440_LOOSE = re.compile(r"^\d+(\.\d+)*((a|b|rc)\d+)?(\.post\d+)?(\.dev\d+)?(\+[a-z0-9]+(\.[a-z0-9]+)*)?$")


def without_paths(document: dict) -> dict:
    """A --list-variants document minus the absolute paths, which differ in spelling between --project and discovery."""
    return {**document, "project": {key: value for key, value in document["project"].items()
                                    if key not in ("root", "file")}}


def check_2_list_variants(ctx: Context) -> str:
    listing = ctx.listing("app")
    app = ctx.dirs["app"]
    expect_eq(listing.get("schema_version"), 1, "schema_version")
    version = listing.get("natpy_version", "")
    expect(isinstance(version, str) and PEP440_LOOSE.match(version) is not None,
           f"natpy_version {version!r} is not a PEP 440 version")

    project = listing["project"]
    expect(os.path.samefile(project["root"], app), f"project.root {project['root']!r} is not {app}")
    expect(os.path.samefile(project["file"], app / "pyproject.toml"), f"project.file {project['file']!r}")
    for key, expected in (("name", "natpy-e2e-app"), ("dist", "natpy-e2e-app"), ("version", "0.1.0"),
                          ("emit", "binary"), ("lib_name", "natpy_e2e_app"), ("default_variant", "alpha")):
        expect_eq(project[key], expected, f"project.{key}")
    expect_eq(project["flavor_extras"], [], "project.flavor_extras (an application publishes nothing)")

    ci = listing["ci"]
    expect_eq(ci["default_label"], "e2e-label", "ci.default_label")
    expect_eq(ci["natpy_group"], "natpy", "ci.natpy_group")
    expect(ci["index_url"] is None and ci["publish_url"] is None, f"ci urls must be null: {ci}")

    variants = listing["variants"]
    names = [variant["name"] for variant in variants]
    expect_eq(names, sorted(names), "variants must be sorted by name")
    expect_eq(names, ["alpha", "beta", "delta", "gamma", "msvc-objc"], "variant names")
    by_name = {variant["name"]: variant for variant in variants}
    for name, variant in by_name.items():
        expect_eq(variant["target"], ctx.host_target, f"{name}.target")
        expect_eq(variant["extra"], ctx.host_extra, f"{name}.extra")
        expect_eq(variant["emit"], "binary", f"{name}.emit")
        expect_eq(variant["flavor_extra"], "", f"{name}.flavor_extra (only a library has one)")
        expect_eq(variant["flavor"], ctx.flavor, f"{name}.flavor (the command line's -O/-flto are the last layer)")
        expect_eq(variant["backends"], ["no_gc"] if name == "beta" else ["gc"], f"{name}.backends")
        expect_eq(variant["ci_label"], "e2e-beta" if name == "beta" else "e2e-label", f"{name}.ci_label")
        expect_eq(variant["publish"], True, f"{name}.publish")
        expect_eq(variant["default"], name == "alpha", f"{name}.default")
        expect_eq(variant["uv_sync_args"], ["--extra", ctx.host_extra],
                  f"{name}.uv_sync_args (the extra is a key of [project.optional-dependencies])")
        output = variant["output"].replace("\\", "/")
        expect(output.startswith(f"build/natpy/{name}/") and Path(output).stem == "natpy_e2e_app",
               f"{name}.output {variant['output']!r} must be build/natpy/{name}/natpy_e2e_app")

    # Implicit discovery walks up from the working directory and must find the same project.
    discovered = ctx.list_variants(None, cwd=app / "src")
    expect(os.path.samefile(discovered["project"]["file"], app / "pyproject.toml"),
           f"discovery from src/ found {discovered['project']['file']!r}")
    expect_eq(without_paths(discovered), without_paths(listing),
              "--list-variants through implicit discovery from a subdirectory")
    return "schema, project, ci and the five variants (sorted, merged flavor, defaults); discovery from src/ agrees"


# ---------------------------------------------------------------------------------------------------------------
# Check 3 -- configuration errors
# ---------------------------------------------------------------------------------------------------------------

BAD_PYPROJECT = """\
[tool.natpy]
optmize = 3
main = "app_main"
target = "host"

[project]
name = "natpy-e2e-bad"
version = "0.1.0"
"""


def check_3_config_error(ctx: Context) -> str:
    bad = ctx.work / "app_bad"
    shutil.copytree(ctx.dirs["app"], bad, ignore=shutil.ignore_patterns("build"))
    with open(bad / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(BAD_PYPROJECT)

    human = ctx.natpy("--project", bad, "--list-variants")
    expect_eq(human.returncode, 2, "exit code of a pyproject.toml with a misspelled key", human)
    text = combined(human)
    expect("pyproject.toml:2:1" in text, "the diagnostic does not point at pyproject.toml:2:1", human)
    expect("optmize" in text, "the diagnostic does not name the misspelled key", human)

    machine = ctx.natpy("--project", bad, "--list-variants", "--error-format", "json")
    expect_eq(machine.returncode, 2, "exit code with --error-format json", machine)
    expect('"stage":"config"' in machine.stdout, 'no line with "stage":"config" on stdout', machine)
    located = []
    for line in machine.stdout.splitlines():
        if line.startswith("{"):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("stage") == "config" and record.get("severity") == "error":
                located.append(record)
    expect(any(str(record.get("file", "")).replace("\\", "/").endswith("pyproject.toml") and
               record.get("line") == 2 and record.get("col") == 1 for record in located),
           f"no config error at pyproject.toml line 2 col 1 in {located}", machine)
    return "unknown key: exit 2, pyproject.toml:2:1 in human output, a config-stage record at line 2 col 1 in JSON"


# ---------------------------------------------------------------------------------------------------------------
# Check 4 -- usage errors
# ---------------------------------------------------------------------------------------------------------------

def check_4_usage_errors(ctx: Context) -> str:
    app = ctx.dirs["app"]
    proc = ctx.natpy("--project", app, app / "src", cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of --project together with a positional input", proc)

    proc = ctx.natpy("--project", app, "--bundle-merge", "-o", ctx.work / "merged", cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of --project together with --bundle-merge", proc)

    proc = ctx.natpy("--project", app, "--variant", "alpha", "--emit", "wheel", "-o", ctx.dist, cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of a wheel emit on a binary variant", proc)

    no_default = ctx.work / "app_nodefault"
    shutil.copytree(app, no_default, ignore=shutil.ignore_patterns("build"))
    pyproject = no_default / "pyproject.toml"
    lines = [line for line in pyproject.read_text(encoding="utf-8").splitlines() if not line.startswith("default-variant")]
    with open(pyproject, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")
    proc = ctx.natpy("--project", no_default, cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of several variants with no default and no --variant", proc)
    expect("variant" in combined(proc).lower(), "the message does not mention the variant", proc)
    return "exit 2 for an input with --project, --bundle-merge with --project, a wheel of a binary, no default variant"


# ---------------------------------------------------------------------------------------------------------------
# Checks 5 and 7 -- the wheels of a library
# ---------------------------------------------------------------------------------------------------------------

class Expected:
    """The names and metadata a library's wheels must have (wheel-distribution.md sections 3, 4 and 6)."""

    def __init__(self, ctx: Context, spec: dict) -> None:
        self.spec = spec
        self.version = spec["version"]
        self.bundle_dirname = f"{spec['lib']}-{self.version}+{ctx.flavor}.natpylib"
        self.flavor_extra = norm_name(f"{ctx.host_extra}-{ctx.flavor}")
        self.payload_dist = norm_name(f"{spec['dist']}-{ctx.host_extra}-{ctx.flavor}")
        self.payload_wheel = f"{wheel_escape(self.payload_dist)}-{self.version}-py3-none-any.whl"
        self.umbrella_wheel = f"{wheel_escape(spec['dist'])}-{self.version}-py3-none-any.whl"
        self.payload_dist_info = f"{wheel_escape(self.payload_dist)}-{self.version}.dist-info"
        self.umbrella_dist_info = f"{wheel_escape(spec['dist'])}-{self.version}.dist-info"
        self.bundle_prefix = (f"{wheel_escape(self.payload_dist)}-{self.version}.data/data/lib/natpy/bundles/"
                              f"{ctx.host_target}/{self.bundle_dirname}/")
        self.marker_path = f"{wheel_escape(spec['dist'])}-{self.version}.data/data/lib/natpy/dists/{spec['dist']}.json"
        self.recipes_path = (f"{wheel_escape(spec['dist'])}-{self.version}.data/data/lib/natpy/recipes/"
                             f"{spec['dist']}.toml")
        umbrella_data = f"{wheel_escape(spec['dist'])}-{self.version}.data/data/lib/natpy"
        payload_data = f"{wheel_escape(self.payload_dist)}-{self.version}.data/data/lib/natpy"
        # wheel entry -> file in the project: a wheel's docs and assets sit under its own distribution's name
        self.umbrella_files = {
            **{f"{umbrella_data}/docs/{spec['dist']}/{dest}": src for dest, src in spec["docs"].items()},
            **{f"{umbrella_data}/assets/{spec['dist']}/{dest}": src for dest, src in spec["assets"].items()},
        }
        self.payload_files = {
            **{f"{payload_data}/docs/{self.payload_dist}/{dest}": src for dest, src in spec["payload_docs"].items()},
            **{f"{payload_data}/assets/{self.payload_dist}/{dest}": src for dest, src in spec["payload_assets"].items()},
        }


def assert_library_listing(ctx: Context, listing: dict, exp: Expected) -> dict:
    spec = exp.spec
    project = listing["project"]
    for key, expected in (("name", spec["dist"]), ("dist", spec["dist"]), ("version", exp.version),
                          ("emit", "library"), ("lib_name", spec["lib"]), ("default_variant", "native"),
                          ("umbrella_wheel", exp.umbrella_wheel), ("extras", [ctx.host_extra]),
                          ("flavor_extras", [exp.flavor_extra]), ("recipes", spec["recipes"])):
        expect_eq(project[key], expected, f"{spec['dist']}: project.{key}")
    expect_eq([variant["name"] for variant in listing["variants"]], ["native"], f"{spec['dist']}: variant names")
    variant = listing["variants"][0]
    for key, expected in (("target", ctx.host_target), ("extra", ctx.host_extra), ("flavor_extra", exp.flavor_extra),
                          ("emit", "library"),
                          ("flavor", ctx.flavor), ("backends", ["gc", "no_gc"]), ("publish", True), ("default", True),
                          ("dist", exp.payload_dist), ("wheel", exp.payload_wheel), ("uv_sync_args", []),
                          ("recipe", ""), ("recipes", [])):
        expect_eq(variant[key], expected, f"{spec['dist']}: variants[native].{key}")
    return variant


def inspect_payload(ctx: Context, exp: Expected, wheel: Path, bundle_on_disk: Path) -> None:
    spec = exp.spec
    what = f"payload wheel {wheel.name}"
    with zipfile.ZipFile(wheel) as zf:
        verify_wheel_structure(zf, exp.payload_dist_info, what)

        wheel_file = zf.read(f"{exp.payload_dist_info}/WHEEL").decode("utf-8").splitlines()
        expect("Wheel-Version: 1.0" in wheel_file and "Root-Is-Purelib: true" in wheel_file and
               "Tag: py3-none-any" in wheel_file, f"{what}: WHEEL is {wheel_file}")
        expect(f"Generator: natpy {ctx.natpy_version}" in wheel_file, f"{what}: Generator line of WHEEL: {wheel_file}")

        headers, _ = parse_metadata(zf.read(f"{exp.payload_dist_info}/METADATA").decode("utf-8"))
        expect_eq(headers[0], ("Metadata-Version", "2.4"), f"{what}: first METADATA header")
        expect_eq(header_values(headers, "Name"), [exp.payload_dist], f"{what}: Name")
        expect_eq(header_values(headers, "Version"), [exp.version], f"{what}: Version")
        expect_eq(header_values(headers, "Summary"), [spec["summary"]], f"{what}: Summary")
        expect_eq(header_values(headers, "License-Expression"), [spec["license"]] if spec["license"] else [],
                  f"{what}: License-Expression")
        expect(not header_values(headers, "Requires-Dist") and not header_values(headers, "Provides-Extra"),
               f"{what}: a payload has no Requires-Dist or Provides-Extra: {headers}")

        # The payload is an ordinary bundle, byte for byte.
        bundle_entries = {name[len(exp.bundle_prefix):]: name for name in zf.namelist() if name.startswith(exp.bundle_prefix)}
        outside = [name for name in zf.namelist()
                   if not name.startswith(exp.bundle_prefix) and not name.startswith(exp.payload_dist_info + "/")
                   and name not in exp.payload_files]
        expect(not outside, f"{what}: entries outside {exp.bundle_prefix}: {outside}")
        check_wheel_files(zf, exp.payload_files, ctx.dirs[spec["key"]], what)
        archive = ctx.archive_name(spec["lib"])
        for required in ("natpylib-manifest.json", f"include/{spec['module']}.h", f"interfaces/{spec['module']}.ntpi",
                         f"lib/{ctx.host_target}/gc/{archive}", f"lib/{ctx.host_target}/no_gc/{archive}"):
            expect(required in bundle_entries, f"{what}: no {exp.bundle_prefix}{required}")
        on_disk = list_files(bundle_on_disk)
        expect_eq(sorted(bundle_entries), sorted(on_disk), f"{what}: files of the bundle against {bundle_on_disk}")
        for relative, path in on_disk.items():
            digest = hashlib.sha256(zf.read(bundle_entries[relative])).hexdigest()
            expect_eq(digest, sha256_file(path), f"{what}: {relative} differs from the bundle on disk")

        manifest = json.loads(zf.read(exp.bundle_prefix + "natpylib-manifest.json").decode("utf-8"))
        expect_eq(manifest["name"], spec["lib"], f"{what}: manifest name")
        expect_eq(manifest["version"], exp.version, f"{what}: manifest version")
        expect_eq(manifest["flavor"], ctx.flavor, f"{what}: manifest flavor")
        expect_eq(manifest.get("distribution"), spec["dist"], f"{what}: manifest distribution")
        expect_eq(manifest.get("natpy_compiler_version"), ctx.natpy_version, f"{what}: manifest natpy_compiler_version")
        dependencies = [(entry["name"], entry["version"]) for entry in manifest.get("dependencies", [])]
        expect_eq(dependencies, spec["dependency_bundles"], f"{what}: manifest dependencies")
        slots = {(slot["platform"], slot["backend"]): slot for slot in manifest["targets"]}
        expect_eq(sorted(slots), [(ctx.host_target, "gc"), (ctx.host_target, "no_gc")], f"{what}: manifest slots")
        for slot in slots.values():
            expect_eq(slot["link"], [archive], f"{what}: manifest link of {slot['backend']}")
            expect_eq(slot.get("ldflags", []), spec["export_flags"],
                      f"{what}: manifest ldflags of {slot['backend']} (stored unexpanded)")
            for key, field in (("ccflags", "export_ccflags"), ("defines", "export_defines"),
                               ("include_dirs", "export_include_dirs")):
                expect_eq(slot.get(key, []), spec[field], f"{what}: manifest {key} of {slot['backend']} (stored unexpanded)")
        expect_eq(manifest["schema_version"], 3, f"{what}: manifest schema_version (the slots carry compile exports)")
        if spec["native_symbol"]:
            # The extra C source of the library is archived next to the modules' objects.
            for backend in ("gc", "no_gc"):
                data = zf.read(f"{exp.bundle_prefix}lib/{ctx.host_target}/{backend}/{archive}")
                expect(spec["native_symbol"].encode("ascii") in data,
                       f"{what}: the {backend} archive does not define {spec['native_symbol']} (the extra C source)")


def check_wheel_files(zf: zipfile.ZipFile, files: dict[str, str], project: Path, what: str) -> None:
    """Every docs/assets entry holds the bytes of its file in the project."""
    names = set(zf.namelist())
    for entry, source in files.items():
        expect(entry in names, f"{what}: no {entry}")
        expect_eq(zf.read(entry), (project / source).read_bytes(), f"{what}: the bytes of {entry}")


def with_extra(requirement: str, extra: str) -> str:
    """`name>=1` -> `name[extra]>=1`: the form the umbrella uses for the dependencies it propagates a target to."""
    name = re.match(r"[A-Za-z0-9][A-Za-z0-9_.-]*", requirement)
    assert name is not None, requirement
    return requirement[:name.end()] + f"[{extra}]" + requirement[name.end():]


def inspect_umbrella(ctx: Context, exp: Expected, wheel: Path, readme: Path | None) -> None:
    spec = exp.spec
    what = f"umbrella wheel {wheel.name}"
    extra = ctx.host_extra
    with zipfile.ZipFile(wheel) as zf:
        verify_wheel_structure(zf, exp.umbrella_dist_info, what)
        payload = [name for name in zf.namelist() if not name.startswith(exp.umbrella_dist_info + "/")]
        expect_eq(payload, sorted([exp.marker_path, *([exp.recipes_path] if spec["recipes"] else []),
                                   *exp.umbrella_files]),
                  f"{what}: entries besides .dist-info")
        check_wheel_files(zf, exp.umbrella_files, ctx.dirs[spec["key"]], what)

        text = zf.read(f"{exp.umbrella_dist_info}/METADATA").decode("utf-8")
        headers, body = parse_metadata(text)
        expect_eq(headers[0], ("Metadata-Version", "2.4"), f"{what}: first METADATA header")
        expect_eq(header_values(headers, "Name"), [spec["dist"]], f"{what}: Name")
        expect_eq(header_values(headers, "Version"), [exp.version], f"{what}: Version")
        expect_eq(header_values(headers, "Summary"), [spec["summary"]], f"{what}: Summary")
        expect_eq(header_values(headers, "License-Expression"), [spec["license"]] if spec["license"] else [],
                  f"{what}: License-Expression")
        expect_eq(header_values(headers, "Author-email"), [spec["author_email"]] if spec["author_email"] else [],
                  f"{what}: Author-email")

        # The dependency graph, in the order wheel-distribution.md section 4.2 gives: the project's own dependencies
        # and the stdlib, then per target extra its payloads, the stdlib's extra and the dependencies' extras.
        expected_dependency_lines = [
            *[f"Requires-Dist: {requirement}" for requirement in spec["requires"]],
            f"Requires-Dist: natpy-stdlib=={ctx.natpy_version}",
            f"Provides-Extra: {extra}",
            f'Requires-Dist: {exp.payload_dist}=={exp.version}; extra == "{extra}"',
            f'Requires-Dist: natpy-stdlib[{extra}]=={ctx.natpy_version}; extra == "{extra}"',
            *[f'Requires-Dist: {with_extra(requirement, extra)}; extra == "{extra}"' for requirement in spec["requires"]],
            # The flavor extra selects the one payload, the stdlib of that flavor and the dependencies' same extra.
            f"Provides-Extra: {exp.flavor_extra}",
            f'Requires-Dist: {exp.payload_dist}=={exp.version}; extra == "{exp.flavor_extra}"',
            f'Requires-Dist: natpy-stdlib[{exp.flavor_extra}]=={ctx.natpy_version}; extra == "{exp.flavor_extra}"',
            *[f'Requires-Dist: {with_extra(requirement, exp.flavor_extra)}; extra == "{exp.flavor_extra}"'
              for requirement in spec["requires"]],
        ]
        dependency_lines = [f"{name}: {value}" for name, value in headers if name in ("Requires-Dist", "Provides-Extra")]
        expect_eq(dependency_lines, expected_dependency_lines, f"{what}: the dependency headers of METADATA")
        if readme is not None:
            expect_eq(header_values(headers, "Description-Content-Type"), ["text/markdown"],
                      f"{what}: Description-Content-Type")
            expected_body = readme.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n")
            expect_eq(body.rstrip("\n"), expected_body, f"{what}: the README body of METADATA")

        marker = json.loads(zf.read(exp.marker_path).decode("utf-8"))
        for key, expected in (("schema_version", 1), ("dist", spec["dist"]), ("version", exp.version),
                              ("lib_name", spec["lib"]), ("natpy_version", ctx.natpy_version),
                              ("recipes", spec["recipes"])):
            expect_eq(marker.get(key), expected, f"{what}: marker {key}")
        targets = marker.get("targets", [])
        expect_eq(len(targets), 1, f"{what}: marker targets")
        for key, expected in (("target", ctx.host_target), ("extra", extra), ("flavors", [ctx.flavor]),
                              ("dists", [exp.payload_dist])):
            expect_eq(targets[0].get(key), expected, f"{what}: marker targets[0].{key}")


def build_library_wheels(ctx: Context, spec: dict, produced: list[Path], extra: tuple = ()) -> tuple[Path, Path]:
    """Builds a library's payload and umbrella wheels and inspects them. Each wheel is appended to `produced` as soon
    as it exists, so the checks that install it still run when only its inspection fails."""
    key = spec["key"]
    project = ctx.dirs[key]
    exp = Expected(ctx, spec)
    listing = ctx.listing(key)
    variant = assert_library_listing(ctx, listing, exp)

    payload = ctx.natpy("--project", project, "--variant", "native", "--emit", "wheel", "-o", ctx.dist, *extra,
                        cwd=ctx.work)
    expect(payload.returncode == 0, f"{spec['dist']}: --emit wheel exited {payload.returncode}", payload)
    payload_wheel = ctx.dist / exp.payload_wheel
    expect(payload_wheel.is_file(), f"{spec['dist']}: no {payload_wheel}", payload)
    produced.append(payload_wheel)
    expect(any("wrote" in line and exp.payload_wheel in line for line in combined(payload).splitlines()),
           f"{spec['dist']}: no 'natpy: wrote ...{exp.payload_wheel}' line", payload)

    umbrella = ctx.natpy("--project", project, "--emit", "umbrella-wheel", "-o", ctx.dist, *extra, cwd=ctx.work)
    expect(umbrella.returncode == 0, f"{spec['dist']}: --emit umbrella-wheel exited {umbrella.returncode}", umbrella)
    umbrella_wheel = ctx.dist / exp.umbrella_wheel
    expect(umbrella_wheel.is_file(), f"{spec['dist']}: no {umbrella_wheel}", umbrella)
    produced.append(umbrella_wheel)

    bundle_on_disk = project / variant["output"] / exp.bundle_dirname
    expect(bundle_on_disk.is_dir(), f"{spec['dist']}: no merged bundle at {bundle_on_disk}")
    inspect_payload(ctx, exp, payload_wheel, bundle_on_disk)
    inspect_umbrella(ctx, exp, umbrella_wheel, project / spec["readme"] if spec["readme"] else None)
    return payload_wheel, umbrella_wheel


def check_umbrella_determinism(ctx: Context, spec: dict, umbrella_wheel: Path) -> None:
    project = ctx.dirs[spec["key"]]
    again = ctx.work / "dist_again"
    proc = ctx.natpy("--project", project, "--emit", "umbrella-wheel", "-o", again, cwd=ctx.work)
    expect(proc.returncode == 0, f"second umbrella build exited {proc.returncode}", proc)
    expect((again / umbrella_wheel.name).read_bytes() == umbrella_wheel.read_bytes(),
           "two builds of the umbrella wheel differ")

    stamped = ctx.work / "dist_epoch"
    env = dict(ctx.env)
    env["SOURCE_DATE_EPOCH"] = SOURCE_DATE_EPOCH_VALUE
    proc = ctx.natpy("--project", project, "--emit", "umbrella-wheel", "-o", stamped, cwd=ctx.work, env=env,
                     env_note=f"SOURCE_DATE_EPOCH={SOURCE_DATE_EPOCH_VALUE}")
    expect(proc.returncode == 0, f"umbrella build with SOURCE_DATE_EPOCH exited {proc.returncode}", proc)
    with zipfile.ZipFile(stamped / umbrella_wheel.name) as zf:
        years = {info.date_time[0] for info in zf.infolist()}
        names = zf.namelist()
    expect_eq(years, {2023}, "entry years of a wheel built with SOURCE_DATE_EPOCH=" + SOURCE_DATE_EPOCH_VALUE)
    with zipfile.ZipFile(umbrella_wheel) as zf:
        expect_eq(names, zf.namelist(), "entry order with SOURCE_DATE_EPOCH")


def check_5_library_a_wheels(ctx: Context) -> str:
    payload, umbrella = build_library_wheels(ctx, LIB_A, ctx.wheels_a)
    check_umbrella_determinism(ctx, LIB_A, umbrella)
    return (f"{payload.name} and {umbrella.name}: names, RECORD re-hashed, METADATA, bundle tree byte for byte, "
            "manifest distribution/ldflags, marker, deterministic umbrella")


# ---------------------------------------------------------------------------------------------------------------
# Check 6 -- the fake virtual environment
# ---------------------------------------------------------------------------------------------------------------

def check_6_fake_venv(ctx: Context) -> str:
    # Only the libraries' wheels are installed: the stdlib is the build tree's own (its fixed directory), so the venv
    # holds no natpy-stdlib marker or bundle, exactly like the uv venv of check 12 with its metadata-only stand-in.
    expect(len(ctx.wheels_a) == 2, "prerequisite check 5 did not produce library A's wheels")
    ctx.venv.mkdir(parents=True, exist_ok=True)
    with open(ctx.venv / "pyvenv.cfg", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"home = {Path(sys.executable).parent}\ninclude-system-site-packages = false\n"
                     f"version = {sys.version.split()[0]}\n")
    installed = sum(install_wheel(wheel, ctx.venv) for wheel in ctx.wheels_a)
    bundle = ctx.bundle_in_venv(LIB_A["lib"], LIB_A["version"])
    expect((bundle / "natpylib-manifest.json").is_file(), f"no manifest in the installed bundle {bundle}")
    marker = ctx.venv / "lib" / "natpy" / "dists" / f"{LIB_A['dist']}.json"
    expect(marker.is_file(), f"no umbrella marker {marker}")
    own_docs = check_listed_docs(ctx, ctx.venv)
    return (f"extracted {installed} files of library A's wheels over {ctx.venv.name}/ (bundle and umbrella marker "
            f"present); --list-docs and --list-docs-json list A's docs, assets and payload docs at their installed "
            f"places; {own_docs}")


def installed_docs(ctx: Context, spec: dict) -> dict:
    """The `--list-docs-json` entry the wheels of `spec` installed into the environment."""
    exp = Expected(ctx, spec)
    payload = {"dist": exp.payload_dist, "target": ctx.host_target, "flavor": ctx.flavor,
               "docs": sorted(spec["payload_docs"]), "assets": sorted(spec["payload_assets"])}
    return {"dist": spec["dist"], "version": spec["version"], "docs": sorted(spec["docs"]),
            "assets": sorted(spec["assets"]),
            "payloads": [payload] if spec["payload_docs"] or spec["payload_assets"] else []}


def check_listed_docs(ctx: Context, venv: Path) -> str:
    """The files of library A sit at the documented places and `--list-docs(-json) --venv` reports them
    (wheel-distribution.md section 7.1). Returns what was found of natpy's own docs."""
    natpy_dir = venv / "lib" / "natpy"
    exp = Expected(ctx, LIB_A)
    for kind, files, dist in (("docs", LIB_A["docs"], LIB_A["dist"]), ("assets", LIB_A["assets"], LIB_A["dist"]),
                              ("docs", LIB_A["payload_docs"], exp.payload_dist)):
        for dest, source in files.items():
            installed = natpy_dir / kind / dist / dest
            expect(installed.is_file(), f"{installed} was not installed")
            expect_eq(installed.read_bytes(), (ctx.dirs["liba"] / source).read_bytes(), f"the bytes of {installed}")

    proc = ctx.natpy("--list-docs-json", "--venv", venv, cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--list-docs-json exited {proc.returncode}", proc)
    document = json.loads(proc.stdout)
    expect_eq(document.get("schema_version"), 1, "--list-docs-json schema_version", proc)
    expect_eq(Path(document["venv"]).resolve(), venv.resolve(), "--list-docs-json venv", proc)
    by_dist = {entry["dist"]: entry for entry in document["distributions"]}
    entry = by_dist.get(LIB_A["dist"])
    expect(entry is not None, f"--list-docs-json does not list {LIB_A['dist']}", proc)
    expected = installed_docs(ctx, LIB_A)
    got = {"dist": entry["dist"], "version": entry["version"], "docs": entry["docs"], "assets": entry["assets"],
           "payloads": [{key: payload[key] for key in ("dist", "target", "flavor", "docs", "assets")}
                        for payload in entry["payloads"]]}
    expect_eq(got, expected, "--list-docs-json entry of library A", proc)
    expect_eq(Path(entry["docs_dir"]).resolve(), (natpy_dir / "docs" / LIB_A["dist"]).resolve(), "docs_dir", proc)
    expect_eq(Path(entry["payloads"][0]["docs_dir"]).resolve(), (natpy_dir / "docs" / exp.payload_dist).resolve(),
              "the payload's docs_dir", proc)

    text = ctx.natpy("--list-docs", "--venv", venv, cwd=ctx.work, flags=False)
    expect(text.returncode == 0, f"--list-docs exited {text.returncode}", text)
    lines = text.stdout.splitlines()
    expect(any(line.startswith(f"{LIB_A['dist']} {LIB_A['version']}  ") and "(4 docs, 1 asset)" in line
               for line in lines), "--list-docs has no line for library A with its counts", text)
    for name in (*LIB_A["docs"], *LIB_A["assets"], *LIB_A["payload_docs"]):
        expect(any(line.strip() == name for line in lines), f"--list-docs does not list {name}", text)
    expect(any(line.startswith(f"  {ctx.host_target} {ctx.flavor}  ") for line in lines),
           "--list-docs has no payload line", text)

    clash = ctx.natpy("--list-docs", "--list-variants", cwd=ctx.work, flags=False)
    expect_eq(clash.returncode, 2, "exit code of --list-docs with --list-variants", clash)

    # Nowhere to look: no --venv, no project above an empty directory, no environment variables.
    nowhere = ctx.work / "no_env"
    nowhere.mkdir(exist_ok=True)
    natpy_prefix = Path(ctx.args.natpy).resolve().parent.parent
    own = natpy_prefix / "lib" / "natpy" / "docs" / "natpy"
    proc = ctx.natpy("--list-docs-json", cwd=nowhere, flags=False)
    if own.is_dir():
        # A staged install (zip, dmg, compiler wheel) carries natpy's manual and spec.
        expect(proc.returncode == 0, f"--list-docs-json from {natpy_prefix} exited {proc.returncode}", proc)
        natpy = next((e for e in json.loads(proc.stdout)["distributions"] if e["dist"] == "natpy"), None)
        expect(natpy is not None and "docs/user-manual.md" in natpy["docs"],
               "natpy's own docs/user-manual.md is not listed", proc)
        return f"natpy's own docs listed from {natpy_prefix}"
    expect_eq(proc.returncode, 2, "exit code of --list-docs with no environment and no docs of natpy's own", proc)
    return "no environment and no docs of natpy's own exits 2 (this natpy is a build tree, not a staged install)"


# ---------------------------------------------------------------------------------------------------------------
# Check 7 -- library B against A through --venv
# ---------------------------------------------------------------------------------------------------------------

def check_7_library_b(ctx: Context) -> str:
    expect(ctx.bundle_in_venv(LIB_A["lib"], LIB_A["version"]).is_dir(), "prerequisite check 6 did not install library A")
    try:
        payload, umbrella = build_library_wheels(ctx, LIB_B, ctx.wheels_b, extra=("--venv", ctx.venv))
    finally:
        # The consumer checks need B installed even when only the inspection of its wheels failed.
        installed = sum(install_wheel(wheel, ctx.venv) for wheel in ctx.wheels_b)
    return (f"{payload.name} and {umbrella.name} built against A: manifest dependencies [{LIB_A['lib']}], umbrella "
            f"requires {LIB_A['dist']}[{ctx.host_extra}]; installed {installed} files")


# ---------------------------------------------------------------------------------------------------------------
# Check 8 -- classic cross-target library build
# ---------------------------------------------------------------------------------------------------------------

def check_8_classic_cross_library(ctx: Context) -> str:
    bundle_a = ctx.bundle_in_venv(LIB_A["lib"], LIB_A["version"])
    expect(bundle_a.is_dir(), "prerequisite check 6 did not install library A")
    out = ctx.work / "cross"
    libb = ctx.dirs["libb"]
    source = libb / "src"
    proc = ctx.natpy("--emit", "library", "--lib-name", LIB_B["lib"], "--lib-version", LIB_B["version"],
                     "--target", "natpy-e2e-cross", "--lib", bundle_a,
                     "--include-dir", libb / "native" / "include", "--extra-source", libb / "native" / "libb_native.cpp",
                     "-I", source, "-o", out, "--out-dir", out / "emit", "--cache-dir", out / "cache", source,
                     cwd=ctx.work)
    expect(proc.returncode == 0, f"--emit library --target natpy-e2e-cross --lib A exited {proc.returncode}", proc)
    bundle = out / f"{LIB_B['lib']}-{LIB_B['version']}+{ctx.flavor}.natpylib"
    manifest_path = bundle / "natpylib-manifest.json"
    expect(manifest_path.is_file(), f"no {manifest_path}", proc)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expect_eq([slot["platform"] for slot in manifest["targets"]], ["natpy-e2e-cross"], "slot of the cross bundle")
    archive = bundle / "lib" / "natpy-e2e-cross" / "gc" / ctx.archive_name(LIB_B["lib"])
    expect(archive.is_file(), f"no archive {archive} in the natpy-e2e-cross slot", proc)
    expect(LIB_B["native_symbol"].encode("ascii") in archive.read_bytes(),
           f"the archive does not define {LIB_B['native_symbol']} (--extra-source)", proc)
    return ("B built for target natpy-e2e-cross with --lib A (which has only the host slot), --include-dir and "
            "--extra-source: exit 0")


# ---------------------------------------------------------------------------------------------------------------
# Checks 9 to 11 -- the consumer
# ---------------------------------------------------------------------------------------------------------------

def require_installed_libraries(ctx: Context) -> None:
    for lib in (LIB_A, LIB_B):
        expect(ctx.bundle_in_venv(lib["lib"], lib["version"]).is_dir(),
               f"the fake virtual environment has no bundle of {lib['dist']} (prerequisite checks 5 to 7)")


def check_9_consumer(ctx: Context) -> str:
    require_installed_libraries(ctx)
    cons = ctx.dirs["cons"]
    env = ctx.consumer_env()
    proc = ctx.natpy("--project", cons, "--variant", "host", "--venv", ctx.venv, "-v", cwd=ctx.work, env=env,
                     env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
    expect(proc.returncode == 0, f"the consumer build exited {proc.returncode}", proc)

    token_b, token_a = (f"{LIB_B['lib']}.lib", f"{LIB_A['lib']}.lib") if ctx.msvc_abi else (f"-l{LIB_B['lib']}", f"-l{LIB_A['lib']}")
    lines = [line for line in combined(proc).splitlines()
             if "running:" in line and token_a in line and token_b in line and ctx.export_flag in line]
    expect(lines, f"no verbose link line with {token_b}, {token_a} and {ctx.export_flag}", proc)
    for line in lines:
        expect(line.index(token_b) < line.index(token_a),
               f"library B's archive must come before library A's on the link line: {line[:600]}")
        expect(line.rfind(ctx.export_flag) > line.rfind(token_a),
               f"A's export flag {ctx.export_flag} must follow A's archive: {line[:600]}")
        expect("consumer_native" in line and line.index("consumer_native") < line.index(token_b),
               f"the application's extra-source object must precede the bundles' archives: {line[:600]}")

    output = run_program(ctx.locate_binary("cons", "host"))
    expect(output.returncode == 0, f"the consumer program exited {output.returncode}", output)
    expect_eq(output.stdout.strip(), CONSUMER_OUTPUT, "consumer program output", output)

    # The same venv found without --venv: UV_PROJECT_ENVIRONMENT, relative to the project root (not to the cwd).
    discovery_env = dict(env)
    discovery_env["UV_PROJECT_ENVIRONMENT"] = "../venv"
    probe = ctx.natpy("--project", cons, "--variant", "host", "--check", cwd=ctx.work, env=discovery_env,
                      env_note="UV_PROJECT_ENVIRONMENT=../venv")
    expect(probe.returncode == 0, f"--check with UV_PROJECT_ENVIRONMENT=../venv exited {probe.returncode}", probe)
    return (f"link line: the application's own object, then B's archive, then A's followed by its export flag "
            f"{ctx.export_flag}; the program printed {CONSUMER_OUTPUT}; UV_PROJECT_ENVIRONMENT finds the venv")


def check_10_missing_export_variable(ctx: Context) -> str:
    require_installed_libraries(ctx)
    proc = ctx.natpy("--project", ctx.dirs["cons"], "--variant", "host", "--venv", ctx.venv, cwd=ctx.work,
                     env=ctx.consumer_env(with_export_flag=False), env_note="NATPY_E2E_EXPORT_LDFLAG unset")
    expect_eq(proc.returncode, 2, "exit code with an undefined variable in a bundle's export flags", proc)
    text = combined(proc)
    expect("NATPY_E2E_EXPORT_LDFLAG" in text, "the message does not name NATPY_E2E_EXPORT_LDFLAG", proc)
    # A failing child build is reported with the command that replays it (project-config.md section 6.2).
    expect("replay" in text and "natpy.rsp" in text, "no 'variant V backend b failed (exit N); replay: natpy @<rsp>' line", proc)
    return "undefined NATPY_E2E_EXPORT_LDFLAG: exit 2 propagated from the child, the message names the variable"


def check_11_unserved_target(ctx: Context) -> str:
    require_installed_libraries(ctx)
    cons = ctx.dirs["cons"]
    proc = ctx.natpy("--project", cons, "--variant", "fake", "--venv", ctx.venv, cwd=ctx.work,
                     env=ctx.consumer_env(), env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
    expect(proc.returncode != 0, "building a variant for a target no payload serves must fail", proc)
    hint = f"{LIB_B['dist']}[natpy-e2e-fake-target]"
    expect(hint in combined(proc), f"the message does not contain the hint {hint}", proc)
    fake_tree = cons / "build" / "natpy" / "fake"
    started = list(fake_tree.rglob("natpy.rsp")) if fake_tree.exists() else []
    expect(not started, f"a child build was started before the dependency check: {started}", proc)
    return f"variant fake (target natpy-e2e-fake-target): exit {proc.returncode} before any child build, hint {hint}"


# ---------------------------------------------------------------------------------------------------------------
# Checks 12 and 16 -- real uv
# ---------------------------------------------------------------------------------------------------------------

def write_stdlib_stand_in(ctx: Context) -> Path:
    """The libraries' umbrellas require natpy-stdlib==<this natpy> and natpy-stdlib[<extra>]: a metadata-only stand-in
    next to the libraries' wheels, since the tree under test ships its stdlib in a fixed directory instead."""
    stub = write_stub_wheel(ctx.dist, "natpy-stdlib", ctx.natpy_version,
                            [ctx.host_extra, norm_name(f"{ctx.host_extra}-{ctx.flavor}")])
    print(f"[{TAG}] wrote the stand-in {stub.name}", flush=True)
    return stub


def local_uv_cache() -> str:
    """A uv cache directory on the machine's own disk.

    uv takes a file lock inside its cache; the work directory may sit on a network share (NFS has no file locks), so
    the cache never lives under it."""
    path = tempfile.mkdtemp(prefix="natpy-e2e-uvcache-")
    atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path


def check_12_real_uv(ctx: Context) -> str:
    uv = shutil.which("uv")
    if uv is None:
        raise CheckSkipped("uv is not on PATH")
    expect(ctx.natpy_version, "prerequisite check 5 did not read natpy_version")
    for lib in (LIB_A, LIB_B):
        for name in (Expected(ctx, lib).payload_wheel, Expected(ctx, lib).umbrella_wheel):
            expect((ctx.dist / name).is_file(), f"prerequisite checks 5 and 7 did not write {name}")

    work = ctx.work / "uv"
    work.mkdir(parents=True, exist_ok=True)
    venv = work / "venv"
    env = dict(ctx.env)
    env["UV_CACHE_DIR"] = local_uv_cache()
    env["UV_NO_CONFIG"] = "1"

    proc = run([uv, "venv", venv, "--python", sys.executable], cwd=work, env=env, env_note="UV_CACHE_DIR, UV_NO_CONFIG=1")
    expect(proc.returncode == 0, f"uv venv exited {proc.returncode}", proc)

    write_stdlib_stand_in(ctx)
    requirement = f"{LIB_B['dist']}[{ctx.host_extra}]"
    proc = run([uv, "pip", "install", "--python", venv, "--no-index", "--find-links", ctx.dist, requirement],
               cwd=work, env=env, env_note="UV_CACHE_DIR, UV_NO_CONFIG=1")
    expect(proc.returncode == 0, f"uv pip install {requirement} exited {proc.returncode}", proc)

    bundles = venv / "lib" / "natpy" / "bundles" / ctx.host_target
    for lib in (LIB_A, LIB_B):
        bundle = bundles / f"{lib['lib']}-{lib['version']}+{ctx.flavor}.natpylib"
        expect((bundle / "natpylib-manifest.json").is_file(), f"uv did not install {bundle}", proc)
        marker = venv / "lib" / "natpy" / "dists" / f"{lib['dist']}.json"
        expect(marker.is_file(), f"uv did not install the marker {marker}", proc)
        recipes = venv / "lib" / "natpy" / "recipes" / f"{lib['dist']}.toml"
        expect(recipes.is_file() == bool(lib["recipes"]),
               f"uv did {'not ' if lib['recipes'] else ''}install the recipe file {recipes}", proc)

    check_listed_docs(ctx, venv)

    consumer = ctx.work / "cons_uv"
    shutil.copytree(ctx.dirs["cons"], consumer, ignore=shutil.ignore_patterns("build"))
    proc = ctx.natpy("--project", consumer, "--variant", "host", "--venv", venv, cwd=ctx.work,
                     env=ctx.consumer_env(), env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
    expect(proc.returncode == 0, f"the consumer build against the uv-installed venv exited {proc.returncode}", proc)
    output = run_program(ctx.locate_binary("cons", "host", project=consumer))
    expect_eq(output.stdout.strip(), CONSUMER_OUTPUT, "program output of the consumer built against the uv venv", output)
    return (f"uv installed both libraries for {ctx.host_extra} into a real venv, docs and assets included; the "
            f"consumer built against it printed {CONSUMER_OUTPUT}")


# ---------------------------------------------------------------------------------------------------------------
# Check 13 -- the stdlib project
# ---------------------------------------------------------------------------------------------------------------

# The targets the stdlib project builds and the flavors it declares (wheel-distribution.md section 9): the
# `{windows-gnu, windows-msvc, windows-clangcl, macos, ios-*, linux, linux-arm64, xbox-*}-{o0, o3-lto, os, os-lto}`
# variants, found here by what they build, not by name. The MSVC templates have no LTO flavor (library-bundles.md
# section 4a); the clang-cl Xbox templates have.
STDLIB_TARGETS = ("windows-x86_64-gnu", "windows-x86_64-msvc", "windows-x86_64-clangcl", "macos-universal", "ios-arm64",
                  "ios-simulator-arm64", "linux-x86_64", "linux-arm64", "xbox-one", "xbox-series", "xbox-one-msvc",
                  "xbox-series-msvc")
STDLIB_FLAVORS = ("o0", "o3-lto", "os", "os-lto")
STDLIB_SHARED_TARGETS = STDLIB_TARGETS
STDLIB_ANDROID_TARGETS = ("android-arm64-v8a", "android-x86_64")   # a library holds the stdlib, so no shared twin
STDLIB_MSVC_TARGETS = ("windows-x86_64-msvc", "xbox-one-msvc", "xbox-series-msvc")
# What CI publishes (packaging.md section 5): no console, MSVC or clang-cl payload.
STDLIB_PUBLISHED_TARGETS = ["android-arm64-v8a", "android-x86_64", "ios-arm64", "ios-simulator-arm64", "linux-x86_64",
                            "macos-universal", "web-wasm32", "windows-x86_64-gnu"]
STDLIB_MSVC_FLAVORS = ("o0", "os")
# The browser: the collector's threads do not exist in a page, and a page loads one module, so no shared twin.
STDLIB_WEB_TARGET = "web-wasm32"


def stdlib_flavors(target: str) -> tuple[str, ...]:
    return STDLIB_MSVC_FLAVORS if target in STDLIB_MSVC_TARGETS else STDLIB_FLAVORS


def stdlib_payload(variant: dict, flavor: str) -> str:
    """The payload distribution of a stdlib variant: one per target and flavor."""
    return norm_name(f"natpy-stdlib-{variant['extra']}-{flavor}")


def check_13_stdlib_variants(ctx: Context) -> str:
    if not (STDLIB_PROJECT / "pyproject.toml").is_file():
        raise CheckSkipped(f"{STDLIB_PROJECT / 'pyproject.toml'} does not exist yet")
    listing = ctx.list_variants(STDLIB_PROJECT, flags=False)
    project = listing["project"]
    for key, expected in (("name", "natpy-stdlib"), ("dist", "natpy-stdlib"), ("emit", "library"),
                          ("lib_name", "natpy_stdlib"), ("version", listing["natpy_version"])):
        expect_eq(project[key], expected, f"stdlib project.{key} (version-source = compiler gives natpy's own version)")
    expect_eq(project["recipes"], STDLIB_RECIPES, "the recipes the stdlib project publishes")
    by_build = {(variant["target"], variant["flavor"]): variant for variant in listing["variants"]}
    for target in (*STDLIB_TARGETS, *STDLIB_ANDROID_TARGETS):
        for flavor in stdlib_flavors(target):
            variant = by_build.get((target, flavor))
            expect(variant is not None, f"the stdlib project lists no variant for target {target}, flavor {flavor} "
                                        f"(has {sorted(by_build)})")
            what = f"stdlib variant {variant['name']}"
            expect_eq(variant["emit"], "library", f"{what}.emit")
            expect_eq(variant["backends"], ["gc", "no_gc"], f"{what}.backends")
            expect_eq(variant["extra"], norm_name(target), f"{what}.extra")
            expect_eq(variant["dist"], stdlib_payload(variant, flavor), f"{what}.dist")
            expect_eq(variant["linkage"], "static", f"{what}.linkage")
    # The shared twins (shared-libraries.md): every desktop target again, its flavor and payload carrying `-shared`.
    for target in STDLIB_SHARED_TARGETS:
        for flavor in stdlib_flavors(target):
            variant = by_build.get((target, flavor + "-shared"))
            expect(variant is not None, f"the stdlib project lists no shared variant for target {target}, flavor "
                                        f"{flavor}")
            what = f"stdlib variant {variant['name']}"
            expect_eq(variant["linkage"], "shared", f"{what}.linkage")
            expect_eq(variant["dist"], stdlib_payload(variant, flavor + "-shared"), f"{what}.dist")
    for flavor in STDLIB_FLAVORS:
        variant = by_build.get((STDLIB_WEB_TARGET, flavor))
        expect(variant is not None, f"the stdlib project lists no variant for target {STDLIB_WEB_TARGET}, flavor {flavor}")
        what = f"stdlib variant {variant['name']}"
        expect_eq(variant["emit"], "library", f"{what}.emit")
        expect_eq(variant["backends"], ["no_gc"], f"{what}.backends")
        expect_eq(variant["extra"], norm_name(STDLIB_WEB_TARGET), f"{what}.extra")
        expect_eq(variant["dist"], stdlib_payload(variant, flavor), f"{what}.dist")
        expect_eq(variant["linkage"], "static", f"{what}.linkage")
        expect((STDLIB_WEB_TARGET, flavor + "-shared") not in by_build,
               f"the stdlib project lists a shared variant for target {STDLIB_WEB_TARGET}, flavor {flavor}")
    msvc_lto = sorted(name for (target, flavor), name in ((key, v["name"]) for key, v in by_build.items())
                      if target in STDLIB_MSVC_TARGETS and "lto" in flavor)
    expect_eq(msvc_lto, [], "the MSVC templates declare no LTO flavor")
    expect_eq(sorted({variant["target"] for variant in listing["variants"] if variant["publish"]}),
              STDLIB_PUBLISHED_TARGETS, "the targets whose stdlib payloads are published")
    return (f"{len(listing['variants'])} variants listed; the library variants for windows-gnu, windows-msvc, "
            "windows-clangcl, macos, ios, linux and both Xbox consoles at o0, o3-lto, os and os-lto (MSVC at o0 and os) "
            "are there, and the -shared twins of every one; the browser's four are no_gc only, with no shared twin; "
            "only mingw, macOS, iOS and the browser are published")


# ---------------------------------------------------------------------------------------------------------------
# Check 14 -- Objective-C
# ---------------------------------------------------------------------------------------------------------------

def check_14_objective_c(ctx: Context) -> str:
    app = ctx.dirs["app"]
    if sys.platform == "darwin":
        proc = ctx.natpy("--project", app, "--variant", "gamma", cwd=ctx.work)
        expect(proc.returncode == 0, f"building variant gamma exited {proc.returncode}", proc)
        output = run_program(ctx.locate_binary("app", "gamma"))
        expect(output.returncode == 0, f"gamma: the program exited {output.returncode}", output)
        expect_eq(output.stdout.split(), GAMMA_OUTPUT, "gamma program output", output)
        return "gamma (.m + .mm, -fobjc-arc, -framework Foundation) printed " + " and ".join(GAMMA_OUTPUT)
    if sys.platform == "win32" and ctx.args.windows_toolchain == "msvc":
        proc = ctx.natpy("--project", app, "--variant", "msvc-objc", cwd=ctx.work)
        expect_eq(proc.returncode, 2, "exit code of a .m source with --windows-toolchain msvc", proc)
        expect("objective-c" in combined(proc).lower(), "the message does not mention Objective-C", proc)
        return "a .m source with --windows-toolchain msvc is refused with exit 2"
    raise CheckSkipped(f"Objective-C sources are exercised on macOS, and refused on Windows with --windows-toolchain "
                       f"msvc (this run: {sys.platform}, toolchain {ctx.args.windows_toolchain or 'default'})")


# ---------------------------------------------------------------------------------------------------------------
# Check 15 -- a virtual environment past the legacy Windows path limit
# ---------------------------------------------------------------------------------------------------------------

def check_15_deep_venv(ctx: Context) -> str:
    """Libraries installed under a virtual environment whose file paths pass 260 characters (a uv cache or a CI
    workspace gets there) load and link: natpy reads every bundle through extended-length paths
    (wheel-distribution.md section 11). cl.exe opens the headers of a bundle itself and cannot open a file whose path
    is that long, whatever LongPathsEnabled says, so with MSVC the check stops at what natpy reads: the front end
    (`--check`) loads both bundles, and no compile is started."""
    require_installed_libraries(ctx)
    deep_root = ctx.work
    for letter in "xyz":
        deep_root = deep_root / (letter * 80)
    deep_venv = deep_root / "venv"
    os.makedirs(fs_path(deep_venv), exist_ok=True)
    try:
        with open(fs_path(deep_venv / "pyvenv.cfg"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(f"home = {Path(sys.executable).parent}\ninclude-system-site-packages = false\n")
        installed = sum(install_wheel(wheel, deep_venv) for wheel in ctx.wheels_a + ctx.wheels_b)
        manifest = deep_venv / "lib" / "natpy" / "bundles" / ctx.host_target / (
            f"{LIB_B['lib']}-{LIB_B['version']}+{ctx.flavor}.natpylib") / "natpylib-manifest.json"
        longest = len(str(deep_venv)) + 1 + max(len(relative) for relative in list_files(deep_venv))
        expect(len(str(manifest)) > 260, f"the premise of the check: {manifest} is only {len(str(manifest))} characters")

        consumer = ctx.work / "cons_deep"
        shutil.copytree(ctx.dirs["cons"], consumer, ignore=shutil.ignore_patterns("build"))
        proc = ctx.natpy("--project", consumer, "--variant", "host", "--venv", deep_venv, *(["--check"] if ctx.cl_syntax else []),
                         cwd=ctx.work, env=ctx.consumer_env(), env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
        expect(proc.returncode == 0, f"the consumer build against a {longest}-character-deep virtual environment "
                                     f"exited {proc.returncode}", proc)
        if ctx.cl_syntax:
            return (f"a virtual environment with {installed} files up to {longest} characters long: the front end loaded "
                    "both bundles (cl.exe cannot open headers that deep, so no compile was started)")
        output = run_program(ctx.locate_binary("cons", "host", project=consumer))
        expect_eq(output.stdout.strip(), CONSUMER_OUTPUT, "program output of the consumer built against the deep venv", output)
    finally:
        fs_rmtree(deep_root)
    return (f"a virtual environment with {installed} files up to {longest} characters long: the consumer loaded both "
            f"bundles, linked them and printed {CONSUMER_OUTPUT}")


# ---------------------------------------------------------------------------------------------------------------
# Check 16 -- the uv project flow of a consumer
# ---------------------------------------------------------------------------------------------------------------

def check_16_uv_project(ctx: Context) -> str:
    """The consumer setup of wheel-distribution.md section 7 with real uv: a project that is not a package
    (`[tool.uv] package = false`) selects its target with an extra of its own, `uv lock` and `uv sync --extra <target>`
    install the libraries' bundles into `<project>/.venv`, and a plain `natpy` in the project directory (the project
    file and the environment both found by discovery) builds and runs the application."""
    uv = shutil.which("uv")
    if uv is None:
        raise CheckSkipped("uv is not on PATH")
    expect(ctx.natpy_version, "prerequisite check 5 did not read natpy_version")
    for lib in (LIB_A, LIB_B):
        for name in (Expected(ctx, lib).payload_wheel, Expected(ctx, lib).umbrella_wheel):
            expect((ctx.dist / name).is_file(), f"prerequisite checks 5 and 7 did not write {name}")
    write_stdlib_stand_in(ctx)

    work = ctx.work / "uvp"
    consumer = work / "cons"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ctx.dirs["cons"], consumer, ignore=shutil.ignore_patterns("build"))
    with open(consumer / "pyproject.toml", "a", encoding="utf-8", newline="\n") as handle:
        handle.write(f'\n[project.optional-dependencies]\n{ctx.host_extra} = ["{LIB_B["dist"]}[{ctx.host_extra}]"]\n'
                     "\n[tool.uv]\npackage = false\n")
    env = dict(ctx.env)
    env["UV_CACHE_DIR"] = local_uv_cache()
    env["UV_NO_CONFIG"] = "1"
    note = "UV_CACHE_DIR, UV_NO_CONFIG=1"
    offline = ["--no-index", "--find-links", ctx.dist, "--python", sys.executable]

    proc = run([uv, "lock", *offline], cwd=consumer, env=env, env_note=note)
    expect(proc.returncode == 0, f"uv lock exited {proc.returncode}", proc)
    lock = (consumer / "uv.lock").read_text(encoding="utf-8")
    for lib in (LIB_A, LIB_B):
        payload = Expected(ctx, lib).payload_dist
        expect(f'name = "{payload}"' in lock, f"uv.lock does not hold the payload {payload}: the extra did not reach it", proc)

    proc = run([uv, "sync", "--extra", ctx.host_extra, *offline], cwd=consumer, env=env, env_note=note)
    expect(proc.returncode == 0, f"uv sync --extra {ctx.host_extra} exited {proc.returncode} (an extra of a project that "
                                 "is not a package)", proc)
    bundles = consumer / ".venv" / "lib" / "natpy" / "bundles" / ctx.host_target
    for lib in (LIB_A, LIB_B):
        bundle = bundles / f"{lib['lib']}-{lib['version']}+{ctx.flavor}.natpylib"
        expect((bundle / "natpylib-manifest.json").is_file(), f"uv sync did not install {bundle}", proc)
        marker = consumer / ".venv" / "lib" / "natpy" / "dists" / f"{lib['dist']}.json"
        expect(marker.is_file(), f"uv sync did not install the marker {marker}", proc)
        recipes = consumer / ".venv" / "lib" / "natpy" / "recipes" / f"{lib['dist']}.toml"
        expect(recipes.is_file() == bool(lib["recipes"]),
               f"uv sync did {'not ' if lib['recipes'] else ''}install the recipe file {recipes}", proc)
    # What the Jenkins template runs: the lock is current, so nothing changes.
    proc = run([uv, "sync", "--locked", "--extra", ctx.host_extra, *offline], cwd=consumer, env=env, env_note=note)
    expect(proc.returncode == 0, f"uv sync --locked --extra {ctx.host_extra} exited {proc.returncode}", proc)

    # No --project, no --variant, no --venv: the project file is found upward from the working directory, the default
    # variant is built, and <root>/.venv is the environment.
    proc = ctx.natpy(cwd=consumer, env=ctx.consumer_env(), env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
    expect(proc.returncode == 0, f"natpy in the uv project directory exited {proc.returncode}", proc)
    output = run_program(ctx.locate_binary("cons", "host", project=consumer))
    expect_eq(output.stdout.strip(), CONSUMER_OUTPUT, "program output of the consumer built in the uv project", output)

    # The plan step of the Jenkins template (wheel-distribution.md section 10): `uv sync --locked --group natpy` without
    # an extra installs the umbrellas of the project's dependencies -- the markers and the recipe files that
    # `--list-variants` reads -- and no payload.
    grouped = work / "cons_group"
    shutil.copytree(ctx.dirs["cons"], grouped, ignore=shutil.ignore_patterns("build"))
    with open(grouped / "pyproject.toml", "a", encoding="utf-8", newline="\n") as handle:
        handle.write(f'\n[dependency-groups]\nnatpy = ["natpy-stdlib=={ctx.natpy_version}"]\n\n[tool.uv]\npackage = false\n')
    proc = run([uv, "lock", *offline], cwd=grouped, env=env, env_note=note)
    expect(proc.returncode == 0, f"uv lock of the project with a natpy group exited {proc.returncode}", proc)
    proc = run([uv, "sync", "--locked", "--group", "natpy", *offline], cwd=grouped, env=env, env_note=note)
    expect(proc.returncode == 0, f"uv sync --locked --group natpy exited {proc.returncode}", proc)
    installed = grouped / ".venv" / "lib" / "natpy"
    for lib in (LIB_A, LIB_B):
        expect((installed / "dists" / f"{lib['dist']}.json").is_file(), f"the group sync did not install the marker of {lib['dist']}", proc)
    expect((installed / "recipes" / f"{LIB_A['dist']}.toml").is_file(), "the group sync did not install library A's recipe file", proc)
    expect(not (installed / "bundles").exists(), "the group sync installed bundles: an extra would have been needed", proc)
    return (f"uv lock + uv sync --extra {ctx.host_extra} on a project with package = false installed both bundles "
            f"into .venv; plain natpy in the project directory built the application and it printed {CONSUMER_OUTPUT}; "
            "`uv sync --locked --group natpy` alone installs the umbrellas' markers and recipe files and no payload")


# ---------------------------------------------------------------------------------------------------------------
# Check 17 -- env-script
# ---------------------------------------------------------------------------------------------------------------

ENV_SCRIPT_PYPROJECT = """\
[project]
name = "natpy-e2e-env"
version = "0.1.0"

[tool.natpy]
main = "envhello"
target = "host"
default-variant = "sdk"

[tool.natpy.variants.sdk]
env-script = ["sdk/setenv@SUFFIX@", "value1"]

[tool.natpy.variants.sdk.env]
NATPY_E2E_FROM_TABLE = "table-${NATPY_E2E_SURELY_UNDEFINED:-fallback}"

[tool.natpy.variants.broken]
env-script = ["sdk/fail@SUFFIX@"]
"""


def check_17_env_script(ctx: Context) -> str:
    """`env-script` (project-config.md section 5.4): the script runs with its arguments (the shell's positional
    parameters on POSIX, `call` arguments on Windows), the environment it leaves is handed to the child builds with the
    `env` table on top (`-v` prints every override), and a failing script is a configuration error that shows its output."""
    windows = os.name == "nt"
    suffix = ".bat" if windows else ".sh"
    project = ctx.work / "env_script"
    (project / "src").mkdir(parents=True)
    (project / "sdk").mkdir()
    with open(project / "src" / "envhello.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("def __main__() -> int:\n    return 0\n")
    if windows:
        scripts = {"setenv.bat": "@echo off\r\nset NATPY_E2E_SDK_ARG=%1\r\nexit /b 0\r\n",
                   "fail.bat": "@echo off\r\necho failing on purpose 1>&2\r\nexit /b 3\r\n"}
    else:
        scripts = {"setenv.sh": 'export NATPY_E2E_SDK_ARG="$1"\n', "fail.sh": "echo 'failing on purpose' >&2\nexit 3\n"}
    for name, text in scripts.items():
        with open(project / "sdk" / name, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    with open(project / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(ENV_SCRIPT_PYPROJECT.replace("@SUFFIX@", suffix))

    proc = ctx.natpy("--project", project, "--variant", "sdk", "--check", "-v", cwd=ctx.work)
    expect(proc.returncode == 0, f"--check of a variant with an env-script exited {proc.returncode}", proc)
    text = combined(proc)
    expect("env NATPY_E2E_SDK_ARG=value1" in text,
           "the child builds do not carry NATPY_E2E_SDK_ARG=value1: the script did not receive its argument", proc)
    expect("env NATPY_E2E_FROM_TABLE=table-fallback" in text, "the env table is not applied on top of the script", proc)

    proc = ctx.natpy("--project", project, "--variant", "broken", "--check", cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of a failing env-script", proc)
    text = combined(proc)
    expect("env-script" in text and "exited with code 3" in text, "the message does not report the script's exit code", proc)
    expect("failing on purpose" in text, "the output of the failing script is not shown", proc)
    return ("env-script: its argument reaches the script, the environment it leaves reaches the child builds under the "
            "env table, and a failing script is a config error (exit 2) with its output")


# ---------------------------------------------------------------------------------------------------------------
# Check 18 -- file groups
# ---------------------------------------------------------------------------------------------------------------

def check_18_file_groups(ctx: Context) -> str:
    """Variant `delta` of the app (project-config.md, "File groups"): native/glue_c.c at optimize 3 with an extra
    define, src/app_glue.py at optimize "s", everything else with the build's own settings. The compile commands that
    `-v` prints show which flags each translation unit got."""
    app = ctx.dirs["app"]
    proc = ctx.natpy("--project", app, "--variant", "delta", "-v", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant delta exited {proc.returncode}", proc)
    commands = [line for line in combined(proc).splitlines() if "[natpy] running:" in line]

    def compile_of(source: str) -> str:
        lines = [line for line in commands if source in line]
        expect(len(lines) == 1, f"expected one command naming {source}, found {len(lines)}", proc)
        return lines[0]

    fast_c = compile_of("glue_c.c")
    expect("-DNATPY_E2E_GROUPED=1" in fast_c, "the C source of the group does not get the group's define", proc)
    expect("/O2" in fast_c if ctx.cl_syntax else "-O3" in fast_c, "the C source of the group is not compiled at optimize 3", proc)
    plain_cpp = compile_of("glue_cpp.cpp")
    expect("NATPY_E2E_GROUPED" not in plain_cpp, "a file outside the group got the group's define", proc)
    expect("-O3" not in plain_cpp and "/O2" not in plain_cpp, "a file outside the group got the group's optimization", proc)

    module = compile_of("app_glue/__init__.cpp")
    expect("/O1" in module and "/Os" in module if ctx.cl_syntax else "-Os" in module,
           "the module of the group is not compiled at optimize s", proc)
    expect("-include-pch" not in module and "/Yu" not in module and " -include " not in module,
           "the module of the group uses the precompiled header, which only fits the build's own flags", proc)
    expect("NATPY_E2E_GROUPED" not in module, "the module's group has no flags, yet the module got the other group's define", proc)

    output = run_program(ctx.locate_binary("app", "delta"))
    expect(output.returncode == 0, f"delta: the program exited {output.returncode}", output)
    expect_eq(output.stdout.strip(), APP_OUTPUT["alpha"], "delta: program output", output)

    # A group whose pattern selects no source of the build is refused before anything is compiled.
    bad = ctx.work / "file_groups_bad"
    shutil.copytree(app, bad, ignore=shutil.ignore_patterns("build"))
    with open(bad / "pyproject.toml", "a", encoding="utf-8", newline="\n") as handle:
        handle.write('\n[[tool.natpy.variants.delta.file-groups]]\nglobs = ["native/no_such_*.c"]\noptimize = 3\n')
    refused = ctx.natpy("--project", bad, "--variant", "delta", "--check", cwd=ctx.work)
    expect_eq(refused.returncode, 2, "exit code of a file group that selects nothing", refused)
    expect("matches no" in combined(refused) and "no_such_" in combined(refused),
           "the message does not name the pattern that selects nothing", refused)
    return ("variant delta: glue_c.c at -O3 with the group's define, app_glue.py at -Os without the precompiled header, "
            "the rest untouched; the program prints 41/100/1; a pattern that selects nothing is a config error (exit 2)")


# ---------------------------------------------------------------------------------------------------------------
# Check 19 -- the version from git, and the release gate
# ---------------------------------------------------------------------------------------------------------------

GIT_VERSION_PYPROJECT = """\
[project]
name = "natpy-e2e-gitver"
dynamic = ["version"]

[tool.natpy]
target = "gitver-target"
version-source = "git"
"""


def check_19_git_version(ctx: Context) -> str:
    """`--lib-version git`, `version-source = "git"` and `--require-tag` (project-config.md section 3.2): the version
    of a small library is `git describe` mapped to PEP 440, and the gate passes only on a clean checkout of the tag."""
    git = shutil.which("git")
    if git is None:
        raise CheckSkipped("git is not on PATH")
    project = ctx.work / "git_version"
    (project / "src").mkdir(parents=True)
    with open(project / "src" / "gitlib.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("def answer() -> int:\n    return 42\n")
    with open(project / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(GIT_VERSION_PYPROJECT)

    git_env = {key: value for key, value in ctx.env.items() if not key.startswith("GIT_")}
    identity = ["-c", "user.name=e2e", "-c", "user.email=e2e@example.org", "-c", "commit.gpgsign=false",
                "-c", "tag.gpgsign=false", "-c", "core.autocrlf=false"]

    def run_git(*argv: str) -> str:
        proc = run([git, *identity, *argv], cwd=project, env=git_env)
        expect(proc.returncode == 0, f"git {' '.join(argv)} exited {proc.returncode}", proc)
        return proc.stdout.strip()

    def version(*options: str, cwd: Path | None = None, expect_code: int = 0, env: dict | None = None,
                target: Path | None = None) -> tuple[str, subprocess.CompletedProcess]:
        proc = ctx.natpy("--project", target or project, "--list-variants", *options, cwd=cwd or ctx.work, env=env)
        expect_eq(proc.returncode, expect_code, f"exit code of --list-variants {' '.join(options)}", proc)
        if expect_code != 0:
            return "", proc
        try:
            return json.loads(proc.stdout)["project"]["version"], proc
        except (ValueError, KeyError) as error:
            fail(f"--list-variants did not print the project version: {error}", proc)
        raise AssertionError("unreachable")

    # Not a repository: the message is git's own, and nothing is listed. A directory of the temporary tree is used,
    # because the work directory may itself sit inside a checkout.
    plain = Path(tempfile.mkdtemp(prefix="natpy-e2e-nogit-"))
    try:
        shutil.copytree(project, plain / "p")
        outside = subprocess.run([git, "-C", str(plain / "p"), "rev-parse", "--git-dir"], capture_output=True)
        if outside.returncode != 0:
            _, proc = version("--lib-version", "git", target=plain / "p", expect_code=2)
            expect("not a git repository" in combined(proc), "the message does not say it is not a repository", proc)
            _, proc = version(target=plain / "p", expect_code=2)  # version-source = "git" alone
            expect("not a git repository" in combined(proc), "version-source = \"git\" does not report it", proc)
    finally:
        shutil.rmtree(plain, ignore_errors=True)

    # A commit and no tag: 0+g<hash> with a warning; the gate refuses it.
    run_git("init", "-q")
    run_git("add", "-A")
    run_git("commit", "-q", "-m", "first")
    found, proc = version("--lib-version", "git")
    expect(re.fullmatch(r"0\+g[0-9a-f]{7,}", found) is not None, f"untagged version is {found!r}, expected 0+g<hash>", proc)
    expect("no tag is reachable" in combined(proc), "no warning that no tag is reachable", proc)
    found_from_file, _ = version()  # version-source = "git" in the file gives the same
    expect_eq(found_from_file, found, "version-source = \"git\" against --lib-version git")
    _, proc = version("--require-tag", "v1.1", expect_code=2)
    expect("is not the release 'v1.1'" in combined(proc) and "no tag is reachable" in combined(proc),
           "the gate does not explain the untagged commit", proc)

    # The tag itself, clean: 1.1, and the gate passes (also for another spelling of the same release).
    run_git("tag", "-a", "-m", "release 1.1", "v1.1")
    found, proc = version("--lib-version", "git")
    expect_eq(found, "1.1", "version on the tag", proc)
    expect("warning" not in combined(proc).lower(), "a warning on a tagged commit", proc)
    expect_eq(version("--require-tag", "v1.1")[0], "1.1", "gate on the tag")
    expect_eq(version("--require-tag", "v1.1.0")[0], "1.1", "gate with another spelling of the release")
    # Classic mode takes the same options: the bundle is named after the git version, and the gate runs first.
    classic = ctx.work / "git_version_classic"
    classic_args = ["--emit", "library", "--lib-name", "gitlib", "--target", ctx.host_target, "-I", "src",
                    "--out-dir", classic / "out", "--cache-dir", classic / "cache", "-o", classic / "bundles", "src"]
    built = ctx.natpy(*classic_args, "--lib-version", "git", "--require-tag", "v1.1", cwd=project)
    expect(built.returncode == 0, f"classic --emit library --lib-version git exited {built.returncode}", built)
    expect((classic / "bundles" / f"gitlib-1.1+{ctx.flavor}.natpylib").is_dir(),
           "the classic bundle is not named after the git version 1.1", built)
    # An explicit version is gated just the same, without asking git.
    expect_eq(version("--lib-version", "1.1.0", "--require-tag", "v1.1")[0], "1.1.0", "gate on an explicit version")
    _, proc = version("--lib-version", "2.0", "--require-tag", "v1.1", expect_code=2)
    expect("version '2.0' is not the release 'v1.1'" in combined(proc), "the gate does not name both versions", proc)
    # A gate that is empty, or whose tag is not itself a release, is an error (never a silent pass).
    _, proc = version("--require-tag", "", expect_code=2)
    expect("--require-tag must not be empty" in combined(proc), "the empty gate is not refused", proc)
    _, proc = version("--require-tag", "v1.1-3-gabc1234", expect_code=2)
    expect("is not a release" in combined(proc), "a describe-shaped tag is not refused", proc)

    # An uncommitted change to a tracked file: the local segment `dirty`, and the gate fails.
    (project / "src" / "gitlib.py").write_text("def answer() -> int:\n    return 43\n", encoding="utf-8", newline="\n")
    found, proc = version("--lib-version", "git")
    expect_eq(found, "1.1+dirty", "version with a modified tracked file", proc)
    _, proc = version("--require-tag", "v1.1", expect_code=2)
    expect("dirty working tree" in combined(proc), "the gate does not report the dirty tree", proc)

    # One more commit: 1.1.post1+g<hash>, and the gate fails.
    refused = ctx.natpy(*classic_args, "--lib-version", "git", "--require-tag", "v1.1", cwd=project)
    expect_eq(refused.returncode, 2, "classic gate on a dirty tree", refused)
    expect("natpy: --require-tag: version '1.1+dirty' is not the release 'v1.1'" in combined(refused),
           "the classic gate does not explain the dirty tree", refused)
    run_git("commit", "-q", "-a", "-m", "second")
    found, proc = version("--lib-version", "git")
    expect(re.fullmatch(r"1\.1\.post1\+g[0-9a-f]{7,}", found) is not None, f"version after one commit is {found!r}", proc)
    _, proc = version("--require-tag", "v1.1", expect_code=2)
    expect("1 commit past the tag" in combined(proc), "the gate does not report the commit past the tag", proc)
    (project / "src" / "gitlib.py").write_text("def answer() -> int:\n    return 44\n", encoding="utf-8", newline="\n")
    found, _ = version("--lib-version", "git")
    expect(found.endswith(".dirty"), f"a dirty tree after the commit gives {found!r}")
    run_git("checkout", "-q", "--", "src/gitlib.py")

    # No git on PATH, natpy run by its absolute path: exit 2 and the message names git.
    nothing = ctx.work / "empty_path"
    nothing.mkdir()
    env = {key: value for key, value in ctx.env.items() if key.upper() != "PATH"}
    env["PATH"] = str(nothing)
    _, proc = version(expect_code=2, env=env)
    expect("needs git on PATH" in combined(proc), "the message does not say git is missing", proc)
    return ("0+g<hash> with a warning when untagged, 1.1 on the tag, 1.1+dirty, 1.1.post1+g<hash>; version-source = "
            "\"git\" agrees with --lib-version git; --require-tag passes only on the clean tag (and refuses an empty "
            "gate, a non-release tag and each mismatch); outside a repository and without git: exit 2")


# ---------------------------------------------------------------------------------------------------------------
# Check 20 -- natpy --check-lock
# ---------------------------------------------------------------------------------------------------------------

def lock_package(name: str, version: str, extras: str = "") -> str:
    text = (f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
            'source = { registry = "https://example.org/simple" }\n')
    return text + (f"\n[package.optional-dependencies]\n{extras}" if extras else "")


def check_20_check_lock(ctx: Context) -> str:
    """`natpy --check-lock` (wheel-distribution.md section 7): a lock whose NatPy distributions are all at the
    compiler's version passes, a stale payload fails at its line in the human and the JSON format, a missing or unreadable
    lock is a usage error, and the lock that real uv wrote for check 16 passes. Needs no build."""
    version = ctx.listing("app").get("natpy_version", "")
    expect(version, "--list-variants reports no natpy_version")
    work = ctx.work / "check_lock"
    work.mkdir(parents=True)
    header = 'version = 1\nrevision = 5\nrequires-python = ">=3.14"\n'
    good = (header + lock_package("natpy-compiler", version) + lock_package("natpy-stdlib", version)
            + lock_package("natpy-stdlib-ios-arm64-os", version) + lock_package("requests", "2.0.0"))
    stale = (header + lock_package("natpy-compiler", version) + lock_package("natpy-stdlib", version)
             + lock_package("natpy-stdlib-ios-arm64-os", "1.8.0"))
    stale_line = stale.split("\n").index('version = "1.8.0"') + 1
    (work / "good.lock").write_text(good, encoding="utf-8", newline="\n")
    (work / "stale.lock").write_text(stale, encoding="utf-8", newline="\n")
    (work / "broken.lock").write_text("[[package]\nname = 1\n", encoding="utf-8", newline="\n")

    proc = ctx.natpy("--check-lock", "--lock", work / "good.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 0, "exit code of a consistent lock", proc)
    expect("agree with the compiler" in combined(proc), "no confirmation for a consistent lock", proc)

    proc = ctx.natpy("--check-lock", "--lock", work / "stale.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code of a lock with a stale payload", proc)
    pattern = rf"stale\.lock:{stale_line}: error: natpy-stdlib-ios-arm64-os is 1\.8\.0 but (the compiler|the locked natpy-compiler) is "
    expect(re.search(pattern, combined(proc)) is not None,
           f"the human message does not name the payload at line {stale_line}", proc)

    proc = ctx.natpy("--check-lock", "--lock", work / "stale.lock", "--error-format", "json", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code of a stale lock in JSON", proc)
    records = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    errors = [record for record in records if record.get("severity") == "error"]
    expect(len(errors) == 1, f"expected one JSON error, got {errors}", proc)
    expect(errors[0].get("line") == stale_line and errors[0].get("stage") == "resolve"
           and errors[0].get("file", "").endswith("stale.lock"), f"the JSON record points elsewhere: {errors[0]}", proc)
    expect("natpy-stdlib-ios-arm64-os is 1.8.0" in errors[0].get("message", ""), "the JSON message does not name the payload", proc)

    # Usage errors: no such file, not TOML, no lock to discover, and a mix with a build.
    proc = ctx.natpy("--check-lock", "--lock", work / "missing.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of a missing lock", proc)
    proc = ctx.natpy("--check-lock", "--lock", work / "broken.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of a lock that is not TOML", proc)
    expect("not valid TOML" in combined(proc), "the message does not say the lock is not TOML", proc)
    empty = work / "empty"
    empty.mkdir()
    proc = ctx.natpy("--check-lock", cwd=empty, flags=False)
    expect_eq(proc.returncode, 2, "exit code with no uv.lock anywhere", proc)
    for clash in (["--variant", "x"], ["--list-variants"], ["a.py"], ["--project", work]):
        proc = ctx.natpy("--check-lock", "--lock", work / "good.lock", *clash, cwd=ctx.work, flags=False)
        expect_eq(proc.returncode, 2, f"exit code of --check-lock with {clash[0]}", proc)
    proc = ctx.natpy("--lock", work / "good.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of --lock without --check-lock", proc)

    # Discovery: ./uv.lock, and the uv.lock beside the pyproject.toml found above the working directory.
    here = work / "here"
    (here / "sub").mkdir(parents=True)
    (here / "uv.lock").write_text(stale, encoding="utf-8", newline="\n")
    (here / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8", newline="\n")
    expect_eq(ctx.natpy("--check-lock", cwd=here, flags=False).returncode, 1, "exit code with ./uv.lock")
    expect_eq(ctx.natpy("--check-lock", cwd=here / "sub", flags=False).returncode, 1,
              "exit code with the uv.lock beside the pyproject.toml above")

    # The lock real uv wrote for check 16 (a stand-in stdlib at the compiler's version), and the same lock with a
    # payload that is behind its umbrella.
    real = ctx.work / "uvp" / "cons" / "uv.lock"
    if not real.is_file():
        return ("good lock passes, stale payload fails at its line (human and JSON), usage errors exit 2, "
                "discovery works; the real uv.lock of check 16 was not available (uv is missing)")
    proc = ctx.natpy("--check-lock", "--lock", real, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 0, "exit code of the uv.lock real uv wrote", proc)
    text = real.read_text(encoding="utf-8")
    payload_block = f'name = "{Expected(ctx, LIB_A).payload_dist}"\nversion = "1.0.0"'
    expect(payload_block in text, "the real uv.lock does not hold the payload of library A at 1.0.0", proc)
    (work / "real_stale.lock").write_text(text.replace(payload_block, payload_block.replace('"1.0.0"', '"0.9.0"')),
                                          encoding="utf-8", newline="\n")
    proc = ctx.natpy("--check-lock", "--lock", work / "real_stale.lock", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code of the real lock with a payload behind its umbrella", proc)
    expect(f"{Expected(ctx, LIB_A).payload_dist} is 0.9.0 but its umbrella {LIB_A['dist']} is 1.0.0" in combined(proc),
           "the umbrella/payload mismatch is not reported", proc)
    return ("good lock passes (exit 0), stale payload fails at its line in human and JSON output (exit 1), missing, "
            "non-TOML and mixed invocations exit 2, discovery finds ./uv.lock and the one beside the pyproject.toml; "
            "the real uv.lock of check 16 passes and fails once a payload is behind its umbrella")


# ---------------------------------------------------------------------------------------------------------------
# Check 21 -- the flavor extras of the umbrella
# ---------------------------------------------------------------------------------------------------------------

FLAVORS_PYPROJECT = """\
[project]
name = "natpy-e2e-flavors"
version = "1.0.0"
dependencies = ["natpy-e2e-liba>=1.0"]

[tool.natpy]
target = "@HOST_TARGET@"
emit = "library"

[tool.natpy.variants.o0]

[tool.natpy.variants.o3-lto]
optimize = 3
lto = true

[tool.natpy.variants.os]
optimize = "s"
"""


GROUP_PYPROJECT = """\
[project]
name = "natpy-e2e-group"
version = "1.0.0"

[tool.natpy]
target = "@HOST_TARGET@"
emit = "library"

[tool.natpy.variants.o0]
wheel-group = ""

[tool.natpy.variants.os]
inherits = "o0"
optimize = "s"

[tool.natpy.variants.os-shared]
inherits = "os"
linkage = "shared"

[tool.natpy.variants.o3]
optimize = 3

[tool.natpy.variants.dbg]
inherits = "o0"
optimize = 1
publish = false

# Its variable exists on no machine: building the group of another target must not read it.
[tool.natpy.variants.elsewhere]
target = "elsewhere"
defines = { SDK = "${NATPY_E2E_NO_SUCH_VARIABLE}" }
wheel-group = ""
"""


def check_group_wheel(ctx: Context) -> None:
    """`wheel-group` (project-config.md section 4.6): `--emit wheel` on one variant builds the flavors that share its
    payload and packs their bundles in one wheel, which the umbrella requires once per target."""
    project = ctx.work / "group"
    (project / "src").mkdir(parents=True)
    (project / "src" / "grouped.py").write_text("def twice(x: int) -> int:\n    return 2 * x\n", encoding="utf-8")
    (project / "pyproject.toml").write_text(GROUP_PYPROJECT.replace("@HOST_TARGET@", ctx.host_target),
                                            encoding="utf-8", newline="\n")
    out = ctx.work / "dist_group"
    # The toolchain of the run without its mode flags: -O would give every variant one flavor.
    proc = ctx.natpy("--project", project, "--variant", "os", "--emit", "wheel", "-o", out,
                     *toolchain_flag(ctx.args, with_mode=False), cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--emit wheel of a grouped variant exited {proc.returncode}", proc)
    esc = "natpy_e2e_group_" + ctx.host_extra.replace("-", "_")
    expect_eq([w.name for w in out.glob("*.whl")], [f"{esc}-1.0.0-py3-none-any.whl"], "the wheels of the group")
    with zipfile.ZipFile(out / f"{esc}-1.0.0-py3-none-any.whl") as zf:
        base = f"{esc}-1.0.0.data/data/lib/natpy/bundles/{ctx.host_target}/"
        manifests = sorted(n for n in zf.namelist() if n.endswith("/natpylib-manifest.json"))
        expect_eq(manifests, [f"{base}natpy_e2e_group-1.0.0+{flavor}.natpylib/natpylib-manifest.json"
                              for flavor in ("o0", "os")], "the bundles in the grouped wheel")

    proc = ctx.natpy("--project", project, "--variant", "os", "--emit", "wheel", "-o", out, "-O", "3", cwd=ctx.work,
                     flags=False)
    expect(proc.returncode == 2 and "applies to the whole 'wheel-group'" in combined(proc),
           "an option that gives the group one flavor must be refused", proc)

    proc = ctx.natpy("--project", project, "--emit", "umbrella-wheel", "-o", out, cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--emit umbrella-wheel of the grouped project exited {proc.returncode}", proc)
    with zipfile.ZipFile(out / "natpy_e2e_group-1.0.0-py3-none-any.whl") as zf:
        headers, _ = parse_metadata(zf.read("natpy_e2e_group-1.0.0.dist-info/METADATA").decode("utf-8"))
        marker = json.loads(zf.read("natpy_e2e_group-1.0.0.data/data/lib/natpy/dists/natpy-e2e-group.json"))
    extra, dist = ctx.host_extra, f"natpy-e2e-group-{ctx.host_extra}"
    found = [value for name, value in headers if name == "Requires-Dist" and value.startswith(dist)]
    expect_eq(found, [f'{name}==1.0.0; extra == "{key}"' for key, name in (
        (extra, dist), (extra, f"{dist}-o3"), (extra, f"{dist}-shared"),
        (f"{extra}-o0", dist), (f"{extra}-o3", f"{dist}-o3"), (f"{extra}-os", dist),
        (f"{extra}-os-shared", f"{dist}-shared"))], "the payloads the umbrella requires")
    host = next(target for target in marker["targets"] if target["target"] == ctx.host_target)
    expect_eq((host["flavors"], host["dists"]),
              (["o0", "o3", "os", "os-shared"], [dist, f"{dist}-o3", dist, f"{dist}-shared"]), "the marker")


def check_21_flavor_extras(ctx: Context) -> str:
    """The umbrella of a library with the flavors o0, o3-lto and os (wheel-distribution.md section 4.2): one extra per
    target, and one per variant, `<target>-<flavor>`, that selects a single payload, the stdlib of that flavor and the
    same extra of every NatPy dependency. With real uv, `lib[<target>-o0]` installs only the o0 payload; a dependency
    that lacks the extra is skipped by uv, and the consumer's build then stops before compiling anything, naming the
    flavors the dependency publishes."""
    version = ctx.natpy_version
    expect(version, "prerequisite check 5 did not read natpy_version")
    check_group_wheel(ctx)
    project = ctx.work / "flavors"
    (project / "src").mkdir(parents=True)
    (project / "pyproject.toml").write_text(FLAVORS_PYPROJECT.replace("@HOST_TARGET@", ctx.host_target),
                                            encoding="utf-8", newline="\n")
    out = ctx.work / "dist_flavors"
    # No mode flags: the command line's -O would give all three variants one flavor.
    proc = ctx.natpy("--project", project, "--emit", "umbrella-wheel", "-o", out, cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--emit umbrella-wheel of the flavors project exited {proc.returncode}", proc)
    wheel = out / "natpy_e2e_flavors-1.0.0-py3-none-any.whl"
    expect(wheel.is_file(), f"no {wheel}", proc)

    extra = ctx.host_extra
    flavors = ["o0", "o3-lto", "os"]
    payloads = {flavor: f"natpy-e2e-flavors-{extra}-{flavor}" for flavor in flavors}
    with zipfile.ZipFile(wheel) as zf:
        headers, _ = parse_metadata(zf.read("natpy_e2e_flavors-1.0.0.dist-info/METADATA").decode("utf-8"))
        marker = json.loads(zf.read("natpy_e2e_flavors-1.0.0.data/data/lib/natpy/dists/natpy-e2e-flavors.json")
                            .decode("utf-8"))
    expected = [
        "Requires-Dist: natpy-e2e-liba>=1.0",
        f"Requires-Dist: natpy-stdlib=={version}",
        f"Provides-Extra: {extra}",
        *[f'Requires-Dist: {payloads[flavor]}==1.0.0; extra == "{extra}"' for flavor in flavors],
        f'Requires-Dist: natpy-stdlib[{extra}]=={version}; extra == "{extra}"',
        f'Requires-Dist: natpy-e2e-liba[{extra}]>=1.0; extra == "{extra}"',
    ]
    for flavor in flavors:
        flavor_extra = f"{extra}-{flavor}"
        expected += [
            f"Provides-Extra: {flavor_extra}",
            f'Requires-Dist: {payloads[flavor]}==1.0.0; extra == "{flavor_extra}"',
            f'Requires-Dist: natpy-stdlib[{flavor_extra}]=={version}; extra == "{flavor_extra}"',
            f'Requires-Dist: natpy-e2e-liba[{flavor_extra}]>=1.0; extra == "{flavor_extra}"',
        ]
    found = [f"{name}: {value}" for name, value in headers if name in ("Requires-Dist", "Provides-Extra")]
    expect_eq(found, expected, "the dependency headers of the flavors umbrella")
    expect_eq(marker["targets"][0]["flavors"], flavors, "marker flavors")

    listing = ctx.list_variants(project, flags=False)
    expect_eq(listing["project"]["flavor_extras"], sorted(f"{extra}-{flavor}" for flavor in flavors),
              "project.flavor_extras")
    expect_eq({variant["name"]: variant["flavor_extra"] for variant in listing["variants"]},
              {flavor: f"{extra}-{flavor}" for flavor in flavors}, "variants[].flavor_extra")

    # A consumer whose flavor the dependency does not publish stops before compiling, with the flavors it does publish.
    require_installed_libraries(ctx)
    cons = ctx.work / "cons_os"
    shutil.copytree(ctx.dirs["cons"], cons, ignore=shutil.ignore_patterns("build"))
    unserved = ctx.natpy("--project", cons, "--variant", "host", "--venv", ctx.venv, "-O", "s",
                         *toolchain_flag(ctx.args, with_mode=False), cwd=ctx.work, env=ctx.consumer_env(),
                         env_note=f"NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}", flags=False)
    expect(unserved.returncode != 0, "a consumer at a flavor no installed library publishes must fail", unserved)
    expect(f"publishes '{ctx.host_target}' at {ctx.flavor}, but not os" in combined(unserved),
           "the message does not say which flavors the dependency publishes", unserved)
    started = list((cons / "build" / "natpy" / "host").rglob("natpy.rsp")) if (cons / "build").exists() else []
    expect(not started, f"a child build was started before the dependency check: {started}", unserved)

    uv = shutil.which("uv")
    if uv is None:
        return ("the flavors umbrella provides the target extra and one extra per flavor with the exact requirements; "
                "a consumer at an unpublished flavor stops with the published ones named; the real-uv install was skipped "
                "(uv is missing)")

    # Real uv: the payloads are metadata-only stand-ins, the libraries' wheels are the ones checks 5 and 7 built.
    write_stdlib_stand_in(ctx)
    for flavor in flavors:
        # Each payload carries docs of its own under its distribution's name (wheel-distribution.md section 3).
        write_stub_wheel(out, payloads[flavor], "1.0.0", [],
                         {f"lib/natpy/docs/{payloads[flavor]}/notes.md": f"{flavor}\n".encode("ascii")})
    work = ctx.work / "uv_flavors"
    work.mkdir(parents=True, exist_ok=True)
    env = dict(ctx.env)
    env["UV_CACHE_DIR"] = local_uv_cache()
    env["UV_NO_CONFIG"] = "1"
    note = "UV_CACHE_DIR, UV_NO_CONFIG=1"

    def install(flavor_extra: str, name: str) -> tuple[subprocess.CompletedProcess, set[str]]:
        venv = work / name
        proc = run([uv, "venv", venv, "--python", sys.executable], cwd=work, env=env, env_note=note)
        expect(proc.returncode == 0, f"uv venv exited {proc.returncode}", proc)
        requirement = f"natpy-e2e-flavors[{flavor_extra}]"
        proc = run([uv, "pip", "install", "--python", venv, "--no-index", "--find-links", ctx.dist, "--find-links", out,
                    requirement], cwd=work, env=env, env_note=note)
        expect(proc.returncode == 0, f"uv pip install {requirement} exited {proc.returncode}", proc)
        listed = run([uv, "pip", "freeze", "--python", venv], cwd=work, env=env, env_note=note)
        expect(listed.returncode == 0, f"uv pip freeze exited {listed.returncode}", listed)
        return proc, {line.split("==")[0].strip().lower().replace("_", "-") for line in listed.stdout.splitlines() if line}

    liba_payload = Expected(ctx, LIB_A).payload_dist
    proc, installed = install(f"{extra}-o0", "venv_o0")
    expect(payloads["o0"] in installed, f"[{extra}-o0] did not install {payloads['o0']}: {sorted(installed)}", proc)
    expect(not ({payloads["o3-lto"], payloads["os"]} & installed),
           f"[{extra}-o0] installed another flavor's payload: {sorted(installed)}", proc)
    expect(liba_payload in installed, f"[{extra}-o0] did not reach the dependency's o0 payload {liba_payload}", proc)
    proc, installed = install(f"{extra}-os", "venv_os")
    expect(payloads["os"] in installed and payloads["o0"] not in installed,
           f"[{extra}-os] installed {sorted(installed)}", proc)
    expect(liba_payload not in installed,
           f"[{extra}-os] installed the dependency's o0 payload, which the extra does not select: {sorted(installed)}", proc)
    expect("natpy-e2e-liba" in installed,
           f"[{extra}-os] did not install the dependency itself: uv must ignore an extra it lacks", proc)

    # Every flavor of the target in one environment: their docs coexist, and removing one payload keeps the others'.
    proc, installed = install(extra, "venv_all")
    docs = {flavor: work / "venv_all" / "lib" / "natpy" / "docs" / payloads[flavor] / "notes.md" for flavor in flavors}
    for flavor, path in docs.items():
        expect(path.is_file() and path.read_text(encoding="ascii") == f"{flavor}\n",
               f"[{extra}] did not install the docs of {payloads[flavor]} at {path}", proc)
    proc = run([uv, "pip", "uninstall", "--python", work / "venv_all", payloads["os"]], cwd=work, env=env,
               env_note=note)
    expect(proc.returncode == 0, f"uv pip uninstall {payloads['os']} exited {proc.returncode}", proc)
    expect(not docs["os"].exists(), f"uninstalling {payloads['os']} left {docs['os']}", proc)
    expect(docs["o0"].is_file() and docs["o3-lto"].is_file(),
           f"uninstalling {payloads['os']} removed another payload's docs", proc)
    return ("the flavors umbrella provides the target extra and one extra per flavor with the exact requirements "
            f"({extra}-o0, -o3-lto, -os); real uv installed only the selected payload, and for a dependency lacking the "
            "extra (liba has no os) installed the dependency without its payload instead of failing; a consumer at an "
            "unpublished flavor stops before compiling, naming the published ones; the docs of the three payloads coexist "
            "in one environment and uninstalling one payload leaves the others'")


# ---------------------------------------------------------------------------------------------------------------
# Check 22 -- exported compile settings
# ---------------------------------------------------------------------------------------------------------------

EXPORTS_CONSUMER_PYPROJECT = """\
[project]
name = "natpy-e2e-exports"
version = "0.1.0"
dependencies = ["natpy-e2e-libb>=1.0"]

[tool.natpy]
main = "exp_main"
target = "@HOST_TARGET@"
default-variant = "host"
sources = ["native/exp_c.c", "native/exp_cpp.cpp"]
include-dirs = ["native"]

[tool.natpy.variants.host]
"""

EXPORTS_NATIVE_BODY = """\
#include "e2e_exported.h"
#ifdef __cplusplus
extern "C" {
#endif
int @PREFIX@_ccflag(void) { return E2E_EXPORTED_CCFLAG; }
int @PREFIX@_define(void) { return E2E_EXPORTED_DEFINE; }
int @PREFIX@_header(void) { return E2E_EXPORTED_HEADER; }
#ifdef __cplusplus
}
#endif
"""

EXPORTS_MAIN_PY = """\
# Fixture of test_project_mode_e2e.py check 22: reads the settings library A and B export, from a C source, a C++ source
# and a NatPy module (whose emitted C++ is compiled with them too).
from natpy import __cpp_include__, __emit_cpp__


@__cpp_include__("e2e_exported.h", cpp_only=True)
class _Exported:
    pass


@__cpp_include__("exp_native.h", cpp_only=True)
class _Native:
    pass


def show(value: int) -> str:
    return str(value)


def module_values() -> str:
    return (show(__emit_cpp__[int]("E2E_EXPORTED_CCFLAG")) + "/" + show(__emit_cpp__[int]("E2E_EXPORTED_DEFINE")) + "/"
            + show(__emit_cpp__[int]("E2E_EXPORTED_HEADER")))


def c_values() -> str:
    return (show(__emit_cpp__[int]("exp_c_ccflag()")) + "/" + show(__emit_cpp__[int]("exp_c_define()")) + "/"
            + show(__emit_cpp__[int]("exp_c_header()")))


def cpp_values() -> str:
    return (show(__emit_cpp__[int]("exp_cpp_ccflag()")) + "/" + show(__emit_cpp__[int]("exp_cpp_define()")) + "/"
            + show(__emit_cpp__[int]("exp_cpp_header()")))


def __main__() -> int:
    print("c " + c_values() + " cpp " + cpp_values() + " module " + module_values())
    return 0
"""

EXPORTS_NATIVE_HEADER = """\
#ifndef EXP_NATIVE_H
#define EXP_NATIVE_H
#ifdef __cplusplus
extern "C" {
#endif
int exp_c_ccflag(void);
int exp_c_define(void);
int exp_c_header(void);
int exp_cpp_ccflag(void);
int exp_cpp_define(void);
int exp_cpp_header(void);
#ifdef __cplusplus
}
#endif
#endif
"""

EXPORT_LIBS_PYPROJECT = """\
[project]
name = "natpy-e2e-explib"
version = "1.0.0"

[tool.natpy]
emit = "library"
target = "@HOST_TARGET@"
backends = ["gc"]

[tool.natpy.variants.warn]
export-ccflags = ["-I/opt/natpy-e2e/sdk/include"]
export-defines = { E2E_ROOT = "C:/natpy-e2e/root" }

[tool.natpy.variants.clean]
export-ccflags = ["-I${NATPY_E2E_EXPORT_INC}", "/W4"]
export-defines = { E2E_CLEAN = 1 }
export-include-dirs = ["${NATPY_E2E_EXPORT_INC:-/opt/natpy-e2e/default}"]

[tool.natpy.variants.strict]
inherits = "warn"
strict-exports = true

[tool.natpy.variants.relative]
export-include-dirs = ["native/include"]

[tool.natpy.variants.plain]
"""


def exported_header(directory: Path, value: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "e2e_exported.h").write_text(f"#define E2E_EXPORTED_HEADER {value}\n", encoding="utf-8", newline="\n")


def check_22_exported_compile_settings(ctx: Context) -> str:
    """The compile settings a library exports (project-config.md section 4.4, library-bundles.md section 5.2): library A
    exports a compiler flag, a define and an include directory (`${NATPY_E2E_EXPORT_INC}`, stored unexpanded) and library
    B overrides the define; an application that links B sees all of them from a .c and a .cpp extra source and from a NatPy
    module, with the variable expanded in its own environment; a different value regenerates the precompiled header; an
    undefined variable stops the build before any compile; and a library warns about (or, strict, refuses) an absolute
    path and refuses a relative include directory."""
    require_installed_libraries(ctx)
    work = ctx.work / "exports"
    consumer = work / "cons"
    (consumer / "src").mkdir(parents=True)
    (consumer / "native").mkdir()
    (consumer / "pyproject.toml").write_text(EXPORTS_CONSUMER_PYPROJECT.replace("@HOST_TARGET@", ctx.host_target),
                                             encoding="utf-8", newline="\n")
    (consumer / "src" / "exp_main.py").write_text(EXPORTS_MAIN_PY, encoding="utf-8", newline="\n")
    (consumer / "native" / "exp_native.h").write_text(EXPORTS_NATIVE_HEADER, encoding="utf-8", newline="\n")
    (consumer / "native" / "exp_c.c").write_text(EXPORTS_NATIVE_BODY.replace("@PREFIX@", "exp_c"), encoding="utf-8",
                                                 newline="\n")
    (consumer / "native" / "exp_cpp.cpp").write_text(EXPORTS_NATIVE_BODY.replace("@PREFIX@", "exp_cpp"), encoding="utf-8",
                                                     newline="\n")
    (consumer / "native" / "include").mkdir()
    first, second = work / "inc_first", work / "inc_second"
    exported_header(first, 11)
    exported_header(second, 12)

    def build(include_dir: Path | None, *extra: str) -> subprocess.CompletedProcess:
        env = ctx.consumer_env()
        if include_dir is None:
            env.pop("NATPY_E2E_EXPORT_INC", None)
        else:
            env["NATPY_E2E_EXPORT_INC"] = str(include_dir)
        return ctx.natpy("--project", consumer, "--variant", "host", "--venv", ctx.venv, *extra, cwd=ctx.work, env=env,
                         env_note=f"NATPY_E2E_EXPORT_INC={include_dir}")

    def program() -> Path:
        listed = {entry["name"]: entry for entry in ctx.list_variants(consumer)["variants"]}
        base = consumer / listed["host"]["output"]
        found = next((path for path in (base, Path(str(base) + ".exe")) if path.is_file()), None)
        expect(found is not None, f"the consumer binary was not written to {base}")
        return found

    def pch_flags_line() -> str:
        wrappers = list(consumer.rglob("natpy_pch_gc.h"))
        expect(wrappers, f"no natpy_pch_gc.h below {consumer}")
        lines = [line for line in wrappers[0].read_text(encoding="utf-8").splitlines() if line.startswith("// flags:")]
        expect(lines, f"{wrappers[0]} has no '// flags:' line")
        return lines[0]

    # The first build: the variable names a directory whose header says 11. Flag 5 comes from A's export-ccflags, the
    # define is B's 8 (B overrides A's 7), and the header is found through A's exported include directory.
    expected = "c 5/8/11 cpp 5/8/11 module 5/8/11"
    proc = build(first, "-v")
    expect(proc.returncode == 0, f"the consumer of the exporting libraries exited {proc.returncode}", proc)
    output = run_program(program())
    expect_eq(output.stdout.strip(), expected, "what the consumer reads from the settings of A and B", output)
    expect("-DE2E_EXPORTED_CCFLAG=5" in combined(proc), "the exported flag is not on any compile command", proc)
    first_pch = pch_flags_line()
    expect("generating precompiled header" in combined(proc), "no precompiled header was generated", proc)

    # The variable's value is the consumer's: another directory gives another header, and the precompiled header, whose
    # key holds the include path and the flags, is regenerated.
    proc = build(second, "-v")
    expect(proc.returncode == 0, f"the second consumer build exited {proc.returncode}", proc)
    output = run_program(program())
    expect_eq(output.stdout.strip(), "c 5/8/12 cpp 5/8/12 module 5/8/12", "the consumer after the variable changed", output)
    expect("generating precompiled header" in combined(proc), "the precompiled header was not regenerated", proc)
    expect(pch_flags_line() != first_pch, "the precompiled header's flag line did not change with the exported value")

    # An undefined variable is a usage error naming the bundle and the variable, before the first compile.
    proc = build(None, "-v")
    expect_eq(proc.returncode, 2, "exit code with the include variable undefined", proc)
    expect("e2e_a" in combined(proc) and "NATPY_E2E_EXPORT_INC" in combined(proc),
           "the message does not name the bundle and the variable", proc)
    expect("S7: compiling" not in combined(proc), "a compile was started before the variable was checked", proc)

    # Producer side: the warning, the strict error, the relative directory, and the manifest schema.
    libs = work / "libs"
    (libs / "src").mkdir(parents=True)
    (libs / "src" / "explib.py").write_text("def answer() -> int:\n    return 42\n", encoding="utf-8", newline="\n")
    (libs / "pyproject.toml").write_text(EXPORT_LIBS_PYPROJECT.replace("@HOST_TARGET@", ctx.host_target),
                                         encoding="utf-8", newline="\n")

    def lib(variant: str, *extra: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return ctx.natpy("--project", libs, "--variant", variant, *extra, cwd=ctx.work, env=env)

    proc = lib("warn", "--check")
    expect_eq(proc.returncode, 0, "exit code of a library that exports an absolute path", proc)
    text = combined(proc)
    expect("warning" in text and "/opt/natpy-e2e/sdk/include" in text and "C:/natpy-e2e/root" in text,
           "no warning naming both absolute values", proc)
    proc = lib("clean", "--check")
    expect_eq(proc.returncode, 0, "exit code of a library that exports variables", proc)
    expect("absolute path" not in combined(proc), "a ${VAR}, a flag like /W4 or a ${VAR:-default} was reported as absolute", proc)
    proc = lib("strict", "--check")
    expect_eq(proc.returncode, 2, "exit code with --strict-exports and an absolute path", proc)
    expect("--strict-exports" in combined(proc), "the strict error does not say why", proc)
    proc = lib("warn", "--check", "--strict-exports")
    expect_eq(proc.returncode, 2, "exit code of --strict-exports on the command line", proc)
    proc = lib("relative", "--check")
    expect_eq(proc.returncode, 2, "exit code of a relative exported include directory", proc)
    expect("native/include" in combined(proc) and "relative" in combined(proc), "no message about the relative directory", proc)

    # The manifest: schema 3 when a slot carries a compile export, 2 when none does -- through the merged writer
    # (project mode) and, below, through the writer of a single build.
    def manifest_of(variant: str) -> dict:
        bundles = list((libs / "build" / "natpy" / variant).glob("natpy_e2e_explib-1.0.0+*.natpylib"))
        expect(bundles, f"variant {variant} wrote no bundle")
        return json.loads((bundles[0] / "natpylib-manifest.json").read_text(encoding="utf-8"))

    inc_env = ctx.consumer_env()
    inc_env["NATPY_E2E_EXPORT_INC"] = str(first)
    proc = lib("clean", env=inc_env)
    expect(proc.returncode == 0, f"building the exporting library exited {proc.returncode}", proc)
    clean = manifest_of("clean")
    expect_eq(clean["schema_version"], 3, "schema_version of a merged manifest that carries compile exports")
    slot = clean["targets"][0]
    expect_eq(slot["ccflags"], ["-I${NATPY_E2E_EXPORT_INC}", "/W4"], "stored ccflags (unexpanded)")
    expect_eq(slot["defines"], ["E2E_CLEAN=1"], "stored defines")
    expect_eq(slot["include_dirs"], ["${NATPY_E2E_EXPORT_INC:-/opt/natpy-e2e/default}"], "stored include_dirs (unexpanded)")
    proc = lib("plain", env=inc_env)
    expect(proc.returncode == 0, f"building the library without exports exited {proc.returncode}", proc)
    plain = manifest_of("plain")
    expect_eq(plain["schema_version"], 2, "schema_version of a manifest without compile exports")
    expect(all(not {"ccflags", "defines", "include_dirs"} & set(entry) for entry in plain["targets"]),
           "a slot without exports gained keys")

    classic = ctx.work / "exports_classic"
    classic_args = ["--emit", "library", "--lib-name", "explib_classic", "--lib-version", "1.0.0", "--target", ctx.host_target,
                    "-I", libs / "src", "--out-dir", classic / "out", "--cache-dir", classic / "cache", "-o", classic / "bundles",
                    libs / "src"]
    proc = ctx.natpy(*classic_args, "--export-ccflag", "-DCLASSIC=1", "--export-define", "A=1", "--export-define", "A=2",
                     "--export-include-dir", "${SDK}/inc", cwd=ctx.work)
    expect(proc.returncode == 0, f"classic --emit library with export options exited {proc.returncode}", proc)
    manifest = json.loads(next((classic / "bundles").glob("explib_classic-1.0.0+*.natpylib")).joinpath(
        "natpylib-manifest.json").read_text(encoding="utf-8"))
    expect_eq(manifest["schema_version"], 3, "schema_version written by a single build with compile exports")
    expect_eq(manifest["targets"][0]["defines"], ["A=2"], "a later --export-define replaces the earlier")
    expect_eq(manifest["targets"][0]["include_dirs"], ["${SDK}/inc"], "stored --export-include-dir")
    proc = ctx.natpy(*classic_args, "--export-include-dir", "inc", cwd=ctx.work)
    expect_eq(proc.returncode, 2, "exit code of a relative --export-include-dir", proc)

    # A manifest from a newer schema than this compiler reads is refused instead of being linked without its exports.
    newer = ctx.work / "exports_newer"
    patched = newer / ctx.bundle_in_venv(LIB_A["lib"], LIB_A["version"]).name
    shutil.copytree(fs_path(ctx.bundle_in_venv(LIB_A["lib"], LIB_A["version"])), fs_path(patched))
    manifest_file = patched / "natpylib-manifest.json"
    document = json.loads(manifest_file.read_text(encoding="utf-8"))
    # One past the newest schema natpy writes (4: shared bundles, library-bundles.md §6).
    document["schema_version"] = 5
    manifest_file.write_text(json.dumps(document, indent=2), encoding="utf-8", newline="\n")
    (newer / "src").mkdir()
    (newer / "src" / "newer_main.py").write_text(
        "from e2e_liba.core import combined\n\n\ndef __main__() -> int:\n    return combined(1)\n",
        encoding="utf-8", newline="\n")
    proc = ctx.natpy("--check", "--lib", patched, "-I", newer / "src", newer / "src" / "newer_main.py", cwd=ctx.work)
    expect_eq(proc.returncode, 1, "exit code of a bundle whose manifest schema is newer than the compiler's", proc)
    expect("schema_version 5" in combined(proc) and "newer natpy" in combined(proc),
           "the message does not say the manifest comes from a newer natpy", proc)
    return ("A's flag, B's define (overriding A's) and A's include directory reach a .c and a .cpp extra source and the "
            "emitted module of the consumer, expanded in its environment; another value regenerates the precompiled header; "
            "an undefined variable exits 2 naming the bundle before any compile; absolute paths warn (or fail with "
            "--strict-exports), ${VAR}, /W4 and ${VAR:-default} do not, a relative directory fails; manifests are "
            "schema 3 only with compile exports")


# ---------------------------------------------------------------------------------------------------------------
# Check 23 -- entry-name
# ---------------------------------------------------------------------------------------------------------------

ENTRY_PYPROJECT = """\
[project]
name = "natpy-e2e-entry"
version = "0.1.0"

[tool.natpy]
main = "entryhello"
target = "host"
entry-name = "natpy_main"
default-variant = "withstub"

[tool.natpy.variants.withstub]
sources = ["native/stub.c"]

[tool.natpy.variants.nostub]

[tool.natpy.variants.lib]
emit = "library"
publish = false
"""

ENTRY_STUB = """\
int natpy_main(int argc, char** argv);
int main(int argc, char** argv) { return natpy_main(argc, argv); }
"""


def check_23_entry_name(ctx: Context) -> str:
    """`entry-name` / `--entry-name` (project-config.md section 4.1): the generated entry function gets the configured C
    symbol, a native stub's own `main` calls it, and its return value is the process exit code."""
    project = ctx.work / "entry_name"
    (project / "src").mkdir(parents=True)
    (project / "native").mkdir()
    with open(project / "src" / "entryhello.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("def __main__() -> int:\n    return 7\n")
    with open(project / "native" / "stub.c", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(ENTRY_STUB)
    with open(project / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(ENTRY_PYPROJECT)

    # Project mode: the stub supplies `main`, which calls the generated natpy_main.
    proc = ctx.natpy("--project", project, "--variant", "withstub", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant withstub exited {proc.returncode}", proc)
    base = project / "build" / "natpy" / "withstub"
    listed = {entry["name"]: entry for entry in ctx.list_variants(project)["variants"]}
    output_path = project / listed["withstub"]["output"]
    program = next((p for p in (output_path, Path(str(output_path) + ".exe")) if p.is_file()), None)
    expect(program is not None, f"the withstub binary was not written to {output_path}", proc)
    ran = run_program(program)
    expect_eq(ran.returncode, 7, "exit code of the program: __main__()'s return value", ran)
    bootstraps = list(base.rglob("__natpy_bootstrap.cpp"))
    expect(bootstraps, f"no __natpy_bootstrap.cpp below {base}", proc)
    text = bootstraps[0].read_text(encoding="utf-8")
    expect('extern "C" int natpy_main(int argc, char** argv) {' in text, "the bootstrap does not define natpy_main", proc)
    expect("int main(" not in text, "the bootstrap still defines main", proc)

    # Without the stub nothing calls natpy_main and there is no `main`: the link fails.
    proc = ctx.natpy("--project", project, "--variant", "nostub", cwd=ctx.work)
    expect_eq(proc.returncode, 3, "exit code of a program without a `main` (a backend failure)", proc)
    expect("linker failed" in combined(proc), "the failure is not the link step's", proc)

    # Classic mode: --entry-name with --extra-source.
    classic_out = ctx.work / "entry_classic"
    classic = ctx.natpy("--main", "entryhello", "-I", project / "src", "--entry-name", "natpy_main",
                        "--extra-source", project / "native" / "stub.c", "--out-dir", classic_out / "out",
                        "--cache-dir", classic_out / "cache", "-o", classic_out / "entry_hello", project / "src",
                        cwd=ctx.work)
    expect(classic.returncode == 0, f"classic build with --entry-name exited {classic.returncode}", classic)
    binary = classic_out / "entry_hello"
    program = next((p for p in (binary, Path(str(binary) + ".exe")) if p.is_file()), None)
    expect(program is not None, f"the classic binary was not written to {binary}", classic)
    expect_eq(run_program(program).returncode, 7, "exit code of the classic program")

    # Invalid names: a usage error on the command line, a config error at the value in the project file.
    bad = ctx.natpy("--entry-name", "1x", "--check", project / "src", cwd=ctx.work)
    expect_eq(bad.returncode, 2, "exit code of --entry-name 1x", bad)
    expect("--entry-name '1x' is not a C identifier" in combined(bad), "the usage error does not name the value", bad)
    empty = ctx.natpy("--entry-name", "", "--check", project / "src", cwd=ctx.work)
    expect_eq(empty.returncode, 2, "exit code of --entry-name with an empty value", empty)
    broken = ctx.work / "entry_name_bad"
    shutil.copytree(project, broken, ignore=shutil.ignore_patterns("build"))
    pyproject = broken / "pyproject.toml"
    pyproject.write_text(pyproject.read_text(encoding="utf-8").replace('"natpy_main"', '"class"'), encoding="utf-8",
                         newline="\n")
    invalid = ctx.natpy("--project", broken, "--variant", "withstub", "--check", cwd=ctx.work)
    expect_eq(invalid.returncode, 2, "exit code of entry-name = \"class\"", invalid)
    expect("pyproject.toml:8:14" in combined(invalid) and "C++ keyword" in combined(invalid),
           "the config error does not point at the value of entry-name", invalid)

    # A library has no entry function: the key is ignored with a warning, and the build succeeds.
    library = ctx.natpy("--project", project, "--variant", "lib", cwd=ctx.work)
    expect(library.returncode == 0, f"building the library variant exited {library.returncode}", library)
    expect("'entry-name' is ignored" in combined(library), "no warning that a library ignores entry-name", library)
    classic_library = ctx.natpy("--emit", "library", "--lib-name", "entry_lib", "--target", ctx.host_target,
                                "--entry-name", "natpy_main", "-I", project / "src", "--out-dir",
                                classic_out / "libout", "--cache-dir", classic_out / "cache", "-o", classic_out / "lib",
                                project / "src", cwd=ctx.work)
    expect(classic_library.returncode == 0, f"classic library build exited {classic_library.returncode}", classic_library)
    expect("--entry-name 'natpy_main' is ignored" in combined(classic_library),
           "no warning from the classic library build", classic_library)
    return ("entry-name = natpy_main: a C stub's main reached the generated entry function and the exit code was 7 "
            "(project and classic mode); no stub = link error; invalid names exit 2 (CLI and file position); "
            "library builds ignore the key with a warning")


# ---------------------------------------------------------------------------------------------------------------
# Check 24 -- published target recipes: the umbrella side, and a recipe of the project's own
# ---------------------------------------------------------------------------------------------------------------

RECIPE_LOCAL_PYPROJECT = """[project]
name = "natpy-e2e-recipe-local"
version = "0.1.0"

[tool.natpy]
main = "recipelocal"

[tool.natpy.recipes.local]
target = "@HOST_TARGET@"
include-dirs = ["native/include"]
defines = { E2E_LOCAL = 3 }
ccflags = ["-DE2E_LOCAL_FLAG=4"]

[tool.natpy.variants.v]
recipe = "local"
defines = { E2E_LOCAL_BASE = 5 }

[tool.natpy.variants.child]
inherits = "v"

[tool.natpy.variants.plain]
target = "@HOST_TARGET@"
"""

RECIPE_LOCAL_MODULE = """from natpy import __cpp_include__, __emit_cpp__


@__cpp_include__("e2e_recipe_local.h", cpp_only=True)
class _Header:
    pass


def local_value() -> int:
    return __emit_cpp__[int]("E2E_LOCAL")


def local_flag() -> int:
    return __emit_cpp__[int]("E2E_LOCAL_FLAG")


def local_base() -> int:
    return __emit_cpp__[int]("E2E_LOCAL_BASE")


def __main__() -> int:
    print(f"{local_value()}/{local_flag()}/{local_base()}")
    return 0
"""

RECIPE_LOCAL_HEADER = "#pragma once\n"


def check_24_published_recipes(ctx: Context) -> str:
    """Recipes (project-config.md sections 4.9 and 12): library A's umbrella wheel carries the recipe file and lists the
    recipes in its marker, and a project's own recipe is merged below its variants."""
    spec = LIB_A
    exp = Expected(ctx, spec)
    umbrella = ctx.dist / exp.umbrella_wheel
    expect(umbrella.is_file(), f"prerequisite check 5 did not write {umbrella}")

    expected_file = "\n".join([
        f"# Written by natpy for the recipes of {spec['dist']}; a consumer reads it, nobody edits it.",
        "[natpy-recipes]",
        "schema-version = 1",
        f'dist = "{spec["dist"]}"',
        f'version = "{spec["version"]}"',
        f'natpy-version = "{ctx.natpy_version}"',
        "",
        "# e2e-host, flattened from: e2e-host, e2e-helper",
        "[recipes.e2e-host]",
        f'target = "{ctx.host_target}"',
        "",
        "[recipes.e2e-host.defines]",
        'E2E_RECIPE_HELPER = "5"',
        'E2E_RECIPE = "${NATPY_E2E_RECIPE_VALUE:-11}"',
        ""])
    with zipfile.ZipFile(umbrella) as zf:
        raw = zf.read(exp.recipes_path)
    expect(b"\r" not in raw, "the recipe file has CR characters")
    expect_eq(raw.decode("utf-8"), expected_file, "the recipe file the umbrella carries")

    # The listing says what the project publishes; the library variant itself builds on no recipe.
    listing = ctx.listing("liba")
    expect_eq(listing["project"]["recipes"], ["e2e-host"], "project.recipes of library A")

    # Two builds of the umbrella write the same recipe file (check 5 compares the whole wheels).
    again = ctx.work / "dist_recipes"
    proc = ctx.natpy("--project", ctx.dirs["liba"], "--emit", "umbrella-wheel", "-o", again, cwd=ctx.work)
    expect(proc.returncode == 0, f"umbrella build exited {proc.returncode}", proc)
    with zipfile.ZipFile(again / umbrella.name) as zf:
        expect_eq(zf.read(exp.recipes_path), raw, "the recipe file of a second umbrella build")

    # A recipe of the project's own: its defines, flags and include directory reach the build, and the listing names
    # the chain a variant was built on (a variant that inherits one keeps it).
    project = ctx.work / "recipe_local"
    (project / "src").mkdir(parents=True)
    (project / "native" / "include").mkdir(parents=True)
    for path, text in ((project / "pyproject.toml", RECIPE_LOCAL_PYPROJECT.replace("@HOST_TARGET@", ctx.host_target)),
                       (project / "src" / "recipelocal.py", RECIPE_LOCAL_MODULE),
                       (project / "native" / "include" / "e2e_recipe_local.h", RECIPE_LOCAL_HEADER)):
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    local = ctx.list_variants(project)
    expect_eq(local["project"]["recipes"], [], "project.recipes of an application (its recipes are local)")
    by_name = {variant["name"]: variant for variant in local["variants"]}
    for name, recipe in (("v", "local"), ("child", "local"), ("plain", "")):
        expect_eq(by_name[name]["recipe"], recipe, f"{name}.recipe")
        expect_eq(by_name[name]["recipes"],
                  [{"dist": "", "name": "local", "version": ""}] if recipe else [], f"{name}.recipes")

    proc = ctx.natpy("--project", project, "--variant", "child", cwd=ctx.work)
    expect(proc.returncode == 0, f"building the variant child exited {proc.returncode}", proc)
    output = project / by_name["child"]["output"]
    program = next((p for p in (output, Path(str(output) + ".exe")) if p.is_file()), None)
    expect(program is not None, f"the child binary was not written to {output}", proc)
    ran = run_program(program)
    expect_eq(ran.stdout.strip(), "3/4/5", "what the program reads from the recipe's define, flag and include directory", ran)
    response = read_response_file(project / "build" / "natpy" / "child" / "gc" / "natpy.rsp")
    expect("E2E_LOCAL=3" in response, "the response file does not carry the recipe's define")

    # An application on library A's recipe: no `target` of its own, the define reads the consumer's environment, and the
    # recipe file is the one the fake virtual environment (check 6) extracted from A's umbrella.
    installed_file = ctx.venv / "lib" / "natpy" / "recipes" / f"{spec['dist']}.toml"
    expect(installed_file.is_file(), f"check 6 did not extract the recipe file {installed_file}")
    rcons = ctx.dirs["rcons"]
    chain = [{"dist": spec["dist"], "name": "e2e-host", "version": spec["version"]}]
    proc = ctx.natpy("--project", rcons, "--venv", ctx.venv, "--list-variants", cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--list-variants of the recipe consumer exited {proc.returncode}", proc)
    listing = json.loads(proc.stdout)
    variant = listing["variants"][0]
    expect_eq(variant["target"], ctx.host_target, "the target the recipe supplies")
    expect_eq(variant["extra"], ctx.host_extra, "the extra of the recipe's target")
    expect_eq(variant["recipe"], f"{spec['dist']}:e2e-host", "variants[host].recipe")
    expect_eq(variant["recipes"], chain, "variants[host].recipes")
    expect_eq(listing["project"]["recipes"], [], "project.recipes of an application")

    env = ctx.consumer_env()
    env["NATPY_E2E_RECIPE_VALUE"] = "42"
    proc = ctx.natpy("--project", rcons, "--venv", ctx.venv, "-v", cwd=ctx.work, env=env,
                     env_note=f"NATPY_E2E_RECIPE_VALUE=42 NATPY_E2E_EXPORT_LDFLAG={ctx.export_flag}")
    expect(proc.returncode == 0, f"building the recipe consumer exited {proc.returncode}", proc)
    expect(any(line.startswith(f"[natpy] recipe {spec['dist']}:e2e-host {spec['version']} from ")
               and line.endswith(f"{spec['dist']}.toml") for line in combined(proc).splitlines()),
           "-v does not name the recipe and the file it was read from", proc)
    output = rcons / variant["output"]
    program = next((p for p in (output, Path(str(output) + ".exe")) if p.is_file()), None)
    expect(program is not None, f"the recipe consumer binary was not written to {output}", proc)
    ran = run_program(program)
    expect_eq(ran.stdout.strip(), "1001/42/5", "what the program reads from the consumer's environment and the recipe", ran)
    response = read_response_file(rcons / "build" / "natpy" / "host" / "gc" / "natpy.rsp")
    expect("E2E_RECIPE=42" in response and "E2E_RECIPE_HELPER=5" in response,
           "the response file does not carry the recipe's defines, expanded")
    # The default of the recipe's own ${NATPY_E2E_RECIPE_VALUE:-11} applies when the consumer defines nothing.
    proc = ctx.natpy("--project", rcons, "--venv", ctx.venv, cwd=ctx.work, env=ctx.consumer_env())
    expect(proc.returncode == 0, f"rebuilding the recipe consumer exited {proc.returncode}", proc)
    ran = run_program(program)
    expect_eq(ran.stdout.strip(), "1001/11/5", "the recipe's default", ran)
    return ("library A's umbrella carries recipes/natpy-e2e-liba.toml (flattened e2e-host, the helper inlined, "
            "deterministic) and its marker lists e2e-host; an application's local recipe (no publish = false, a relative "
            "include directory) reached the build with its define, ccflag and include directory and the listing "
            "names the recipe; an application with no target of its own built on "
            "natpy-e2e-liba:e2e-host from the venv: target, defines expanded in its environment, -v and the listing name "
            "the chain")


# ---------------------------------------------------------------------------------------------------------------
# Check 25 -- using a recipe that cannot be used
# ---------------------------------------------------------------------------------------------------------------

def check_25_recipe_errors(ctx: Context) -> str:
    """Every way a `recipe = "dist:name"` can fail (project-config.md sections 9, 10 and 12): the configuration errors
    (exit 2) and the installation problems (exit 1) are told apart, each names the way out, and an error inside the
    recipe file points into it."""
    spec = LIB_A
    installed_file = ctx.venv / "lib" / "natpy" / "recipes" / f"{spec['dist']}.toml"
    installed_marker = ctx.venv / "lib" / "natpy" / "dists" / f"{spec['dist']}.json"
    expect(installed_file.is_file() and installed_marker.is_file(), "check 6 did not install library A's umbrella")
    head = ('[project]\nname = "natpy-e2e-recipe-errors"\nversion = "0.1.0"\n'
            f'dependencies = ["{spec["dist"]}>=1.0"]\n[tool.natpy]\nmain = "recipe_main"\n')

    def project(name: str, recipe: str, extra: str = "") -> Path:
        directory = ctx.work / f"recipe_errors_{name}"
        (directory / "src").mkdir(parents=True, exist_ok=True)
        with open(directory / "src" / "recipe_main.py", "w", encoding="utf-8", newline="\n") as handle:
            handle.write("def __main__() -> int:\n    return 0\n")
        with open(directory / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
            handle.write(head + extra + f'[tool.natpy.variants.v]\nrecipe = "{recipe}"\n')
        return directory

    def environment(name: str, file_text: str | None, marker_recipes: list | None = None) -> Path:
        """A small virtual environment holding only library A's marker and a (possibly altered) recipe file."""
        root = ctx.work / f"recipe_env_{name}"
        marker = json.loads(installed_marker.read_text(encoding="utf-8"))
        if marker_recipes is not None:
            marker["recipes"] = marker_recipes
        (root / "lib" / "natpy" / "dists").mkdir(parents=True, exist_ok=True)
        (root / "lib" / "natpy" / "dists" / installed_marker.name).write_text(json.dumps(marker), encoding="utf-8")
        if file_text is not None:
            (root / "lib" / "natpy" / "recipes").mkdir(parents=True, exist_ok=True)
            with open(root / "lib" / "natpy" / "recipes" / installed_file.name, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(file_text)
        return root

    good = installed_file.read_text(encoding="utf-8")
    ok = environment("ok", good)
    listing = ["--list-variants"]

    # Extras do not select recipes: a configuration error at the value, with the spelling that works.
    directory = project("extras", f"{spec['dist']}[x]:e2e-host")
    proc = ctx.natpy("--project", directory, "--venv", ok, *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of a recipe reference with extras", proc)
    expect("pyproject.toml:8:10" in combined(proc) and f"extras do not select recipes; write '{spec['dist']}:e2e-host'"
           in combined(proc), "the extras hint is missing or misplaced", proc)

    # A distribution the project does not declare.
    directory = project("undeclared", "not-declared:e2e-host")
    proc = ctx.natpy("--project", directory, "--venv", ok, *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of a recipe of an undeclared distribution", proc)
    expect("which the project does not declare" in combined(proc), "no 'does not declare' message", proc)

    # No virtual environment at all: an installation problem with the command that fixes it.
    directory = project("noenv", f"{spec['dist']}:e2e-host")
    proc = ctx.natpy("--project", directory, *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code with no virtual environment", proc)
    expect("run `uv sync`" in combined(proc) and "none was found" in combined(proc),
           "the 'none was found ... run `uv sync`' message is missing", proc)

    # Not installed in the environment that exists.
    empty = ctx.work / "recipe_env_empty"
    (empty / "lib" / "natpy" / "dists").mkdir(parents=True, exist_ok=True)
    proc = ctx.natpy("--project", directory, "--venv", empty, *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code with the library not installed", proc)
    expect(f"{spec['dist']} is not installed: run `uv sync`" in combined(proc), "no 'is not installed' message", proc)

    # A name the library does not publish: a configuration error with the way out.
    directory = project("typo", f"{spec['dist']}:e2e-hots")
    proc = ctx.natpy("--project", directory, "--venv", ok, *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 2, "exit code of an unknown recipe name", proc)
    expect(f"publishes no recipe 'e2e-hots' (did you mean 'e2e-host'?); available: e2e-host" in combined(proc),
           "the unknown-name message lacks the suggestion or the available names", proc)

    # The marker lists no recipes (a release that predates them, or defines none): reinstalling cannot help, so the
    # message says to upgrade; the file missing or damaged although the marker lists recipes: reinstall.
    reinstall = f"uv sync --reinstall-package {spec['dist']}"
    directory = project("damaged", f"{spec['dist']}:e2e-host")
    proc = ctx.natpy("--project", directory, "--venv", environment("norecipes", good, marker_recipes=[]), *listing,
                     cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code with a marker that lists no recipes", proc)
    expect(f"{spec['dist']} {spec['version']} publishes no recipes (it may predate NatPy 1.12 or define none): upgrade "
           "it, or choose a library that publishes them" in combined(proc) and "reinstall" not in combined(proc),
           "the message for a library that publishes no recipes is wrong", proc)
    for name, venv in (("nofile", environment("nofile", None)),
                       ("badtoml", environment("badtoml", "[natpy-recipes\nschema-version = 1\n")),
                       ("schema", environment("schema", good.replace("schema-version = 1", "schema-version = 2"))),
                       ("sources", environment("sources", good.replace("[recipes.e2e-host]\n",
                                                                       '[recipes.e2e-host]\nsources = ["x.c"]\n')))):
        proc = ctx.natpy("--project", directory, "--venv", venv, *listing, cwd=ctx.work, flags=False)
        expect_eq(proc.returncode, 1, f"exit code with a damaged installation ({name})", proc)
        expect(reinstall in combined(proc), f"the reinstall hint is missing ({name})", proc)

    # A build reads only the recipes its variant uses: variant a (a recipe of its own) builds while library A, which
    # variant b's recipe comes from and an extra declares, is not installed; b reports it at its own line; a listing,
    # which needs every variant, reports it too.
    selection = ctx.work / "recipe_errors_selection"
    (selection / "src").mkdir(parents=True, exist_ok=True)
    selection_toml = ('[project]\nname = "natpy-e2e-recipe-selection"\nversion = "0.1.0"\n'
                      f'[project.optional-dependencies]\nother = ["{spec["dist"]}>=1.0"]\n'
                      '[tool.natpy]\nmain = "recipe_main"\ndefault-variant = "a"\n'
                      f'[tool.natpy.recipes.local]\ntarget = "{ctx.host_target}"\n'
                      '[tool.natpy.variants.a]\nrecipe = "local"\n'
                      f'[tool.natpy.variants.b]\nrecipe = "{spec["dist"]}:e2e-host"\n')
    with open(selection / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(selection_toml)
    with open(selection / "src" / "recipe_main.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write("def __main__() -> int:\n    return 0\n")
    b_line = selection_toml[:selection_toml.index(f'recipe = "{spec["dist"]}:e2e-host"')].count("\n") + 1
    for label, selected in (("variant a", ["--variant", "a"]), ("the default variant", [])):
        proc = ctx.natpy("--project", selection, "--venv", empty, *selected, "--check", cwd=ctx.work)
        expect_eq(proc.returncode, 0, f"--check of {label} while library A is not installed", proc)
        expect("is not installed" not in combined(proc), f"{label} asked for library A", proc)
    proc = ctx.natpy("--project", selection, "--venv", empty, "--variant", "a", cwd=ctx.work)
    expect_eq(proc.returncode, 0, "building variant a while library A is not installed", proc)
    for label, selected in (("--check of variant b", ["--variant", "b", "--check"]),
                            ("building variant b", ["--variant", "b"])):
        proc = ctx.natpy("--project", selection, "--venv", empty, *selected, cwd=ctx.work)
        expect_eq(proc.returncode, 1, f"exit code of {label} while library A is not installed", proc)
        expect(f"pyproject.toml:{b_line}:" in combined(proc)
               and f"{spec['dist']} is not installed: run `uv sync`" in combined(proc),
               f"{label} does not report the missing library at variant b's recipe", proc)
    proc = ctx.natpy("--project", selection, "--venv", empty, "--list-variants", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code of --list-variants while library A is not installed", proc)
    proc = ctx.natpy("--project", selection, "--venv", ok, "--variant", "b", "--check", cwd=ctx.work)
    expect_eq(proc.returncode, 0, "--check of variant b with library A installed", proc)

    # The reader's errors point into the recipe file, as JSON too (span.file), followed by the resolve error.
    forbidden = good.replace("[recipes.e2e-host]\n", '[recipes.e2e-host]\nsources = ["x.c"]\n')
    forbidden_line = forbidden[:forbidden.index("sources = ")].count("\n") + 1
    venv = environment("sources_json", forbidden)
    proc = ctx.natpy("--project", directory, "--venv", venv, *listing, "--error-format", "json", cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 1, "exit code of a recipe file with a forbidden key", proc)
    diagnostics = [json.loads(line) for line in (proc.stdout + proc.stderr).splitlines() if line.startswith("{") and '"stage"' in line]
    in_file = [d for d in diagnostics if d.get("file", "").replace("\\", "/").endswith("/recipes/" + installed_file.name)]
    expect(in_file and "'sources' cannot be set in a recipe" in in_file[0]["message"]
           and in_file[0].get("line") == forbidden_line and in_file[0].get("col") == 1,
           f"no diagnostic at the forbidden key inside the recipe file: {diagnostics}", proc)

    # A natpy that is not the one that wrote the file: a warning for a library, an error for natpy-stdlib (check 26).
    old = good.replace(f'natpy-version = "{ctx.natpy_version}"', 'natpy-version = "0.0.1"')
    proc = ctx.natpy("--project", directory, "--venv", environment("oldnatpy", old), *listing, cwd=ctx.work, flags=False)
    expect_eq(proc.returncode, 0, "exit code with a recipe file another natpy wrote", proc)
    expect("were written by natpy 0.0.1" in combined(proc), "no warning about the natpy that wrote the file", proc)

    # An error inside the recipe file: the variable nobody defines, at its place in the file, and a note at the reference.
    broken = good.replace("${NATPY_E2E_RECIPE_VALUE:-11}", "${NATPY_E2E_NOT_DEFINED}")
    venv = environment("undefined", broken)
    proc = ctx.natpy("--project", directory, "--venv", venv, "--check", cwd=ctx.work, env=ctx.consumer_env())
    expect_eq(proc.returncode, 2, "exit code of an undefined variable in a recipe", proc)
    line = broken[:broken.index("${NATPY_E2E_NOT_DEFINED}")].count("\n") + 1
    expect(f"{installed_file.name}:{line}:" in combined(proc) and "undefined variable 'NATPY_E2E_NOT_DEFINED'" in combined(proc),
           "the error does not point at the variable inside the recipe file", proc)
    expect("the recipe 'natpy-e2e-liba:e2e-host' is inherited by variant 'v'" in combined(proc),
           "no note at the reference in pyproject.toml", proc)
    expect(not list((directory / "build").rglob("natpy.rsp")), "a child build was started before the recipe was expanded")
    return ("extras in a reference, an undeclared distribution, an unknown name: exit 2 at the value; no environment, "
            "not installed, no recipes, a missing, truncated, other-schema or forbidden-key file: exit 1 with the "
            "command that fixes it; the file's own errors point into it (also in JSON) and the reference gets a note; "
            "an undefined variable in a recipe stops before any child; a variant that uses no external recipe builds "
            "(and --checks) while the library of another variant's recipe is not installed, that variant reports it at "
            "its own line, and a listing reports it too")


# ---------------------------------------------------------------------------------------------------------------
# Check 26 -- the recipes of the stdlib
# ---------------------------------------------------------------------------------------------------------------

STDLIB_RECIPES = ["android-arm64-v8a", "android-x86_64", "ios-arm64", "ios-simulator-arm64", "linux", "macos", "web",
                  "windows-gnu"]


def check_26_stdlib_recipes(ctx: Context) -> str:
    """The `natpy-stdlib` umbrella publishes the recipes of the platforms the stdlib builds (project-config.md section 12,
    wheel-distribution.md section 9): the umbrella natpy writes for the stdlib project carries exactly the published
    names, a consumer that names them gets the platform's target, extra and `uv sync` arguments, a desktop
    recipe builds and runs, and a stdlib written by another natpy is refused."""
    if not (STDLIB_PROJECT / "pyproject.toml").is_file():
        raise CheckSkipped(f"{STDLIB_PROJECT / 'pyproject.toml'} does not exist")
    expect(ctx.listing("app"), "no listing of the app project")
    out = ctx.work / "stdlib_umbrella"
    proc = ctx.natpy("--project", STDLIB_PROJECT, "--emit", "umbrella-wheel", "-o", out, cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--emit umbrella-wheel of the stdlib project exited {proc.returncode}", proc)
    wheels = sorted(out.glob("natpy_stdlib-*.whl"))
    expect(len(wheels) == 1, f"expected one natpy_stdlib umbrella in {out}, found {[w.name for w in wheels]}", proc)
    with zipfile.ZipFile(wheels[0]) as zf:
        names = zf.namelist()
        recipe_member = next((n for n in names if n.endswith("/lib/natpy/recipes/natpy-stdlib.toml")), None)
        marker_member = next((n for n in names if n.endswith("/lib/natpy/dists/natpy-stdlib.json")), None)
        expect(recipe_member is not None and marker_member is not None, f"the umbrella lacks the recipe file or the marker: {names}")
        recipe_text = zf.read(recipe_member).decode("utf-8")
        marker = json.loads(zf.read(marker_member).decode("utf-8"))
    expect_eq(marker["recipes"], STDLIB_RECIPES, "the recipes the stdlib marker lists")
    document = tomllib.loads(recipe_text)
    expect_eq(sorted(document["recipes"]), STDLIB_RECIPES, "the recipes the stdlib recipe file holds")
    expect_eq(document["natpy-recipes"]["natpy-version"], ctx.natpy_version, "natpy-version of the recipe file")
    expect_eq(document["natpy-recipes"]["dist"], "natpy-stdlib", "dist of the recipe file")
    # A fresh environment holding the stdlib umbrella (a metadata-only stand-in for the payloads, like check 12).
    venv = ctx.work / "stdlib_venv"
    venv.mkdir(parents=True, exist_ok=True)
    with open(venv / "pyvenv.cfg", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"home = {Path(sys.executable).parent}\ninclude-system-site-packages = false\n")
    expect(install_wheel(wheels[0], venv) == 2, "the umbrella should hold the marker and the recipe file")

    desktop = None
    if sys.platform == "win32":
        # Windows desktop publishes LLVM-mingw only: an MSVC or clang-cl run's tree stdlib has no published recipe.
        desktop = None if ctx.cl_syntax or ctx.clang_cl else "windows-gnu"
    elif sys.platform == "darwin":
        desktop = "macos"
    project = ctx.work / "stdlib_recipes"
    (project / "src").mkdir(parents=True, exist_ok=True)
    with open(project / "src" / "stdlib_recipe_main.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write('def __main__() -> int:\n    print("recipe-ok")\n    return 0\n')
    pyproject = (
        '[project]\nname = "natpy-e2e-stdlib-recipes"\nversion = "0.1.0"\n\n'
        '[project.optional-dependencies]\nweb-wasm32 = ["natpy-stdlib[web-wasm32]"]\nios-arm64 = ["natpy-stdlib[ios-arm64]"]\n\n'
        '[tool.natpy]\nmain = "stdlib_recipe_main"\n\n'
        '[tool.natpy.variants.page]\nrecipe = "natpy-stdlib:web"\n\n'
        '[tool.natpy.variants.ios]\nrecipe = "natpy-stdlib:ios-arm64"\n'
        + (f'\n[tool.natpy.variants.desktop]\nrecipe = "natpy-stdlib:{desktop}"\n' if desktop else "")
    )
    with open(project / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write(pyproject)

    # Environment variable names are case-insensitive on Windows, and os.environ spells them in upper case there.
    sdk_variables = {"IOS_SDK", "IOS_SIMULATOR_SDK"}
    env = {name: value for name, value in ctx.env.items() if name.upper() not in sdk_variables}
    proc = ctx.natpy("--project", project, "--venv", venv, "--list-variants", cwd=ctx.work, env=env, flags=False)
    expect(proc.returncode == 0, f"--list-variants of the stdlib consumer exited {proc.returncode}", proc)
    by_name = {variant["name"]: variant for variant in json.loads(proc.stdout)["variants"]}
    for variant, recipe, target in (("page", "web", "web-wasm32"), ("ios", "ios-arm64", "ios-arm64")):
        entry = by_name[variant]
        expect_eq(entry["target"], target, f"{variant}.target")
        expect_eq(entry["extra"], target, f"{variant}.extra")
        expect_eq(entry["uv_sync_args"], ["--extra", target], f"{variant}.uv_sync_args")
        expect_eq(entry["recipe"], f"natpy-stdlib:{recipe}", f"{variant}.recipe")
        expect_eq([use["name"] for use in entry["recipes"]], [recipe], f"{variant}.recipes")

    # The desktop recipe of the host builds (and runs) against the tree's stdlib.
    ran = "listed only"
    if desktop is not None:
        args = ["--project", project, "--variant", "desktop", "--venv", venv]
        proc = ctx.natpy(*args, *(["--check"] if sys.platform == "darwin" else []), cwd=ctx.work, env=env)
        expect(proc.returncode == 0, f"building the desktop variant (natpy-stdlib:{desktop}) exited {proc.returncode}", proc)
        if sys.platform == "win32":
            listing = json.loads(ctx.natpy(*args[:2], "--venv", venv, "--list-variants", cwd=ctx.work, env=env,
                                           flags=False).stdout)
            output = project / next(v for v in listing["variants"] if v["name"] == "desktop")["output"]
            program = next((p for p in (output, Path(str(output) + ".exe")) if p.is_file()), None)
            expect(program is not None, f"the desktop binary was not written to {output}", proc)
            result = run_program(program)
            expect_eq(result.stdout.strip(), "recipe-ok", "what the program built on the stdlib recipe printed", result)
            ran = f"built and ran with natpy-stdlib:{desktop}"
        else:
            ran = f"type-checked with natpy-stdlib:{desktop}"

    # The stdlib's recipes were written by another natpy than this one: refused, with the way to fix the pins.
    stale = ctx.work / "stdlib_venv_stale"
    shutil.copytree(venv, stale)
    recipe_file = stale / "lib" / "natpy" / "recipes" / "natpy-stdlib.toml"
    text = recipe_file.read_text(encoding="utf-8").replace(f'natpy-version = "{ctx.natpy_version}"', 'natpy-version = "0.0.1"')
    with open(recipe_file, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    proc = ctx.natpy("--project", project, "--venv", stale, "--list-variants", cwd=ctx.work, env=env, flags=False)
    expect_eq(proc.returncode, 1, "exit code with a natpy-stdlib written by another natpy", proc)
    expect("align the natpy-compiler and natpy-stdlib pins" in combined(proc),
           "no 'align the natpy-compiler and natpy-stdlib pins' message", proc)

    # No environment: the stdlib's recipes come with the compiler's dependency group.
    lonely = ctx.work / "stdlib_recipes_noenv"
    shutil.copytree(project, lonely, ignore=shutil.ignore_patterns("build"))
    proc = ctx.natpy("--project", lonely, "--list-variants", cwd=ctx.work, env=env, flags=False)
    expect_eq(proc.returncode, 1, "exit code with no virtual environment", proc)
    expect("run `uv sync --group natpy`" in combined(proc), "no 'uv sync --group natpy' hint", proc)
    return (f"the stdlib umbrella carries exactly {len(STDLIB_RECIPES)} recipes (marker and file agree, producer-local export "
            f"flags absent); a consumer gets the target, extra and uv arguments of web and ios-arm64; "
            f"{ran}; another natpy's recipes exit 1 with the "
            "align hint")


# ---------------------------------------------------------------------------------------------------------------
# Check 27 -- a Visual Studio project instead of a build
# ---------------------------------------------------------------------------------------------------------------

def find_msbuild() -> str | None:
    """MSBuild.exe of the newest Visual Studio (or Build Tools) with MSBuild, through vswhere."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        return None
    proc = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires", "Microsoft.Component.MSBuild",
                           "-find", r"MSBuild\**\Bin\MSBuild.exe"], capture_output=True, text=True)
    found = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return found[0] if proc.returncode == 0 and found else None


def local_dir(ctx: Context) -> Path:
    """A directory on the machine's own disk, removed when the run ends. MSBuild's file tracking (the .tlog files
    beside the objects) intermittently fails on the network share CI workspaces live on, and its up-to-date checks
    compare the share server's timestamps with the local clock's; a developer's build tree is on one local disk."""
    path = Path(tempfile.mkdtemp(prefix="natpy-msbuild-"))
    atexit.register(shutil.rmtree, path, True)
    return path


def check_27_visual_studio(ctx: Context) -> str:
    """Three variants of a copy of the app, generated one at a time into one directory, so the configurations
    accumulate. Everywhere the files are checked as text (a host without MSVC writes the project for `--windows-toolchain
    msvc` too); with MSVC on Windows, msbuild builds them."""
    project = local_dir(ctx) / "vs_app"
    shutil.copytree(ctx.dirs["app"], project, ignore=shutil.ignore_patterns("build"))
    # epsilon links the NatPy libraries shared: a DLL-consuming configuration that deploys them (shared-libraries.md).
    pyproject = project / "pyproject.toml"
    pyproject.write_text(pyproject.read_text(encoding="utf-8") +
                         '\n[tool.natpy.variants.epsilon]\ninherits = "alpha"\nlinkage = "shared"\n',
                         encoding="utf-8", newline="\n")
    vs_dir = project / "vs"
    # Elsewhere the project is written for MSVC: the host's own compiler and archiver options do not apply, and a
    # ClangCL project builds with Visual Studio's clang-cl, never a `--cxx`.
    flags = list(ctx.flags)
    if ctx.clang_cl:
        for option in ("--cxx", "--ar"):
            while option in flags:
                at = flags.index(option)
                del flags[at:at + 2]
    elif not ctx.cl_syntax:
        for option in ("--cxx", "--ar", "--windows-toolchain"):
            while option in flags:
                at = flags.index(option)
                del flags[at:at + 2]
        flags += ["--windows-toolchain", "msvc"]
    variants = ("alpha", "beta", "delta", "epsilon")
    for variant in variants:
        proc = ctx.natpy("--project", project, "--variant", variant, "--emit-vcxproj", vs_dir, *flags, cwd=ctx.work,
                         flags=False)
        expect(proc.returncode == 0, f"--emit-vcxproj of variant {variant} exited {proc.returncode}", proc)
    vcxproj = vs_dir / "natpy_e2e_app.vcxproj"
    expect(vcxproj.is_file(), f"no {vcxproj}")
    text = vcxproj.read_text(encoding="utf-8")
    for variant in variants:
        expect(f'<ProjectConfiguration Include="{variant}|x64">' in text, f"the project has no configuration {variant}")
    expect(text.count("<RuntimeLibrary>MultiThreadedDLL</RuntimeLibrary>") == 4, "a configuration is not /MD")
    builds = ctx.cl_syntax or ctx.clang_cl
    expect(not builds or "NATPY_SHARED_natpy_stdlib" in text, "epsilon does not import the stdlib's declarations")
    expect(not ctx.clang_cl or "<PlatformToolset>ClangCL</PlatformToolset>" in text, "the project is not a ClangCL one")
    expect("%(AdditionalDependencies)" not in text, "the link inherits MSBuild's default libraries")
    expect("NATPY_RT_NO_GC" in text, "beta (no_gc) does not define NATPY_RT_NO_GC")
    expect("<CompileAs>CompileAsC</CompileAs>" in text, "glue_c.c is not compiled as C")
    expect("NATPY_E2E_GROUPED=1" in text, "delta's file group does not reach its C source")
    expect("app_glue.py" in text and "<None Include=" in text, "the .py sources are not listed")
    expect((vs_dir / "natpy_e2e_app.sln").is_file() and (vs_dir / "natpy_e2e_app.vcxproj.filters").is_file(),
           "no solution or filters next to the project")
    records = {variant: json.loads((vs_dir / "natpy" / f"{variant}.json").read_text(encoding="utf-8")) for variant in variants}
    # natpy deploys epsilon's libraries when it writes (and before every build regenerates) the project, by content.
    beside_epsilon = sorted(p.name for p in Path(records["epsilon"]["output"]).parent.iterdir())
    expect(any("natpy_stdlib" in name for name in beside_epsilon),
           f"writing epsilon's project did not deploy the stdlib's library beside its output: {beside_epsilon}")
    objects = [unit["object"] for unit in records["alpha"]["units"]]
    expect(len(objects) == len(set(objects)), f"two translation units share an object: {objects}")
    emitted = Path(records["alpha"]["generated_root"]) / "app_main" / "__init__.cpp"
    lines = [line for line in emitted.read_text(encoding="utf-8").splitlines() if line.startswith("#line ") and "\"" in line]
    expect(lines and all(Path(line.split('"')[1]).is_absolute() for line in lines),
           f"{emitted} has a #line directive with a relative path")
    expect(any("app_main.py" in line for line in lines), f"{emitted} has no #line directive naming app_main.py")
    structure = ("four configurations (alpha, beta no_gc, delta file groups, epsilon shared linkage) in one project, "
                 "absolute #line paths")

    if not builds:
        return structure + "; msbuild runs only with MSVC or clang-cl on Windows"
    msbuild = find_msbuild()
    if msbuild is None:
        raise CheckSkipped("vswhere finds no MSBuild.exe")

    def build(variant: str) -> subprocess.CompletedProcess:
        return run([msbuild, vcxproj, f"-p:Configuration={variant}", "-p:Platform=x64", "-m", "-nologo", "-v:detailed"],
                   cwd=project, env=ctx.env)

    for variant in variants:
        proc = build(variant)
        expect(proc.returncode == 0, f"msbuild of configuration {variant} exited {proc.returncode}", proc)
        if variant == "epsilon":
            beside = sorted(p.name for p in Path(records[variant]["output"]).parent.iterdir())
            expect("natpy_stdlib.dll" in beside, f"msbuild did not deploy the stdlib's DLL beside epsilon: {beside}")
        output = run_program(Path(records[variant]["output"]))
        expect(output.returncode == 0, f"{variant}: the program exited {output.returncode}", output)
        expect_eq(output.stdout.strip(), APP_OUTPUT.get(variant, APP_OUTPUT["alpha"]), f"{variant}: program output", output)
        log = combined(proc)
        compiler, linker = (r"clang-cl\.exe", r"lld-link\.exe") if ctx.clang_cl else (r"CL\.exe", r"link\.exe")
        compiles = [line for line in log.splitlines() if re.search(rf"\b{compiler}\b.*/c\b", line, re.IGNORECASE)]
        expect(compiles, f"the msbuild log names no {compiler} compile", proc)
        # A ClangCL compile also turns off the -Wall that clang-cl reads MSBuild's warning level as.
        required = ("/std:c++20", "/EHsc", "/MD ", "/bigobj", "/clang:-Wno-all") if ctx.clang_cl else \
            ("/std:c++20", "/permissive-", "/EHsc", "/MD ", "/bigobj")
        for flag in required:
            expect(any(flag in line for line in compiles), f"no compile of {variant} carries {flag.strip()}", proc)
        for flag in ("/MDd", "/RTC1", "/sdl ", "/JMC"):
            expect(not any(flag in line for line in compiles), f"a compile of {variant} carries {flag.strip()}", proc)
        links = [line for line in log.splitlines() if re.search(rf"\b{linker}\b", line, re.IGNORECASE)]
        expect(links and not any("user32.lib" in line.lower() for line in links),
               f"the link of {variant} carries MSBuild's default libraries", proc)

    # A function body: one pass, the new output. A new module: the project asks for a reload.
    glue = project / "src" / "app_main.py"
    glue.write_text(glue.read_text(encoding="utf-8").replace('print(f"{c_answer()}', 'print(f"vs:{c_answer()}'),
                    encoding="utf-8", newline="\n")
    proc = build("alpha")
    expect(proc.returncode == 0, f"msbuild after a body edit exited {proc.returncode}", proc)
    output = run_program(Path(records["alpha"]["output"]))
    expect_eq(output.stdout.strip(), "vs:" + APP_OUTPUT["alpha"], "alpha after a body edit", output)
    (project / "src" / "extra_mod.py").write_text("def unused() -> int:\n    return 1\n", encoding="utf-8", newline="\n")
    proc = build("alpha")
    expect(proc.returncode != 0 and "reload it and build again" in combined(proc),
           "adding a module does not ask for a reload", proc)
    proc = build("alpha")
    expect(proc.returncode == 0, f"msbuild of the reloaded project exited {proc.returncode}", proc)
    return (structure + f"; msbuild built and ran each {'ClangCL ' if ctx.clang_cl else ''}configuration with natpy's "
            "flags, a body edit rebuilt in one pass, a new module asked for a reload")


# ---------------------------------------------------------------------------------------------------------------
# Check 28 -- Visual Studio projects for the consoles
# ---------------------------------------------------------------------------------------------------------------

# The stdlib's recipes a console game builds on, copied from its pyproject.toml so the check follows them: the
# clang-cl ones, or with MSVC the `-msvc` ones. None is published.
XBOX_RECIPES = ("windows-clangcl", "xbox-common", "xbox-one", "xbox-series")
XBOX_PLATFORMS = {"xbox-one": ("Gaming.Xbox.XboxOne.x64", "gen8", "_GAMING_XBOX_XBOXONE"),
                  "xbox-series": ("Gaming.Xbox.Scarlett.x64", "gen9", "_GAMING_XBOX_SCARLETT")}
XBOX_MSVC_RECIPES = ("windows-msvc", "xbox-msvc-common", "xbox-one-msvc", "xbox-series-msvc")
XBOX_CLANG_MARCH = {"xbox-one": "btver2", "xbox-series": "znver2"}


def gdk_vctargets(work: Path, msbuild: str) -> Path | None:
    """A copy of the VC targets of `msbuild`'s Visual Studio with the GDK's console platforms added, which is how a
    machine whose Visual Studio has no GDK integration builds Gaming.Xbox.* projects (the GDK's "build without
    installing" setup). None when the GDK does not ship the platforms for that Visual Studio."""
    vc_root = Path(msbuild).parents[2] / "Microsoft" / "VC"   # <VS>\MSBuild\Current\Bin\MSBuild.exe
    versions = sorted(path.name for path in vc_root.glob("v1[0-9]0") if (path / "Microsoft.Cpp.Default.props").is_file())
    if not versions:
        return None
    version = versions[-1]
    edition = Path(os.environ["GXDKLatest"]).parent
    studio = {"v170": "VS2022", "v180": "VS2026"}.get(version)
    platforms = [edition / "xbox" / "build" / str(studio) / gen / version / "Platforms" for gen in ("gen8", "gen9")]
    if studio is None or not all(path.is_dir() for path in platforms):
        return None
    merged = work / "vctargets" / version
    if merged.exists():
        shutil.rmtree(merged)
    shutil.copytree(vc_root / version, merged)
    for path in platforms:
        shutil.copytree(path, merged / "Platforms", dirs_exist_ok=True)
    return merged


def check_28_visual_studio_consoles(ctx: Context) -> str:
    """The stdlib for both consoles (natpy's own project, o0), a game on the stdlib's Xbox recipes searching those
    bundles, its project, and msbuild of both Gaming.Xbox.* configurations. Visual Studio here has no GDK integration,
    so msbuild loads a copy of its VC targets with the GDK's platforms added (`VCTargetsPath`). Nothing is deployed
    or run; the outputs (which carry a copy of the console OS image) are removed."""
    if not (ctx.cl_syntax or ctx.clang_cl):
        raise CheckSkipped("console projects build with MSVC or clang-cl on Windows only")
    suffix = "" if ctx.clang_cl else "-msvc"
    if not os.environ.get("GXDKLatest"):
        raise CheckSkipped("GXDKLatest is not set: the GDK is not installed")
    msbuild = find_msbuild()
    if msbuild is None:
        raise CheckSkipped("vswhere finds no MSBuild.exe")
    vctargets = gdk_vctargets(ctx.work, msbuild)
    if vctargets is None:
        raise CheckSkipped(f"the GDK at {Path(os.environ['GXDKLatest']).parent} has no console platforms for {msbuild}")

    bundles = ctx.work / "xbox_stdlib"
    for console in XBOX_PLATFORMS:
        target = console + suffix
        proc = ctx.natpy("--project", STDLIB_PROJECT, "--variant", f"{target}-o0", "-o", bundles / target,
                         cwd=ctx.work, flags=False)
        expect(proc.returncode == 0, f"the {target} stdlib exited {proc.returncode}", proc)

    project = ctx.work / "vs_xbox"
    (project / "src").mkdir(parents=True, exist_ok=True)
    with open(project / "src" / "xbox_main.py", "w", encoding="utf-8", newline="\n") as handle:
        handle.write('def __main__() -> int:\n    print("console")\n    return 0\n')
    variants = "".join(f'\n[tool.natpy.variants.{target}]\nrecipe = "{target}"\nlib-search = ["{(bundles / target).as_posix()}"]\n'
                       for target in (console + suffix for console in XBOX_PLATFORMS))
    with open(project / "pyproject.toml", "w", encoding="utf-8", newline="\n") as handle:
        handle.write('[project]\nname = "natpy-e2e-xbox"\nversion = "0.1.0"\n\n[tool.natpy]\nmain = "xbox_main"\n\n'
                     + recipe_tables(STDLIB_PROJECT / "pyproject.toml", XBOX_RECIPES if ctx.clang_cl else XBOX_MSVC_RECIPES)
                     + variants)
    vs_dir = project / "vs"
    proc = ctx.natpy("--project", project, "--emit-vcxproj", vs_dir, cwd=ctx.work, flags=False)
    expect(proc.returncode == 0, f"--emit-vcxproj of the console game exited {proc.returncode}", proc)
    vcxproj = vs_dir / "natpy_e2e_xbox.vcxproj"
    text = vcxproj.read_text(encoding="utf-8")

    built = []
    int_dir = local_dir(ctx)
    for console, (platform, _, define) in XBOX_PLATFORMS.items():
        target = console + suffix
        expect(f'<ProjectConfiguration Include="{target}|{platform}">' in text, f"no {target}|{platform} configuration")
        record = json.loads((vs_dir / "natpy" / f"{target}.json").read_text(encoding="utf-8"))
        proc = run([msbuild, vcxproj, f"-p:Configuration={target}", f"-p:Platform={platform}",
                    f"-p:VCTargetsPath={vctargets}\\", f"-p:IntDir={int_dir / target}\\", "-m", "-nologo", "-v:normal"],
                   cwd=project, env=ctx.env)
        expect(proc.returncode == 0, f"msbuild of {target}|{platform} exited {proc.returncode}", proc)
        log = combined(proc)
        expect(re.search(rf'/D\s*"?{define}=1', log) is not None, f"the compiles of {target} lack {define}", proc)
        expect("xgameplatform.lib" in log.lower(), f"the link of {target} lacks the stdlib's console libraries", proc)
        if ctx.clang_cl:
            march = f"/clang:-march={XBOX_CLANG_MARCH[console]}"
            expect(march in log and "lld-link.exe" in log.lower(), f"{target} is not built by clang-cl with {march}", proc)
        output = Path(record["output"])
        expect(output.is_file(), f"msbuild of {target} wrote no {output}", proc)
        shutil.rmtree(output.parent, ignore_errors=True)
        built.append(f"{target} ({platform})")
    return "msbuild built " + " and ".join(built) + " through the GDK's platforms"


# ---------------------------------------------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------------------------------------------

# ---------------------------------------------------------------------------------------------------------------
# Check 29 -- shared linkage
# ---------------------------------------------------------------------------------------------------------------

SHARED_PYPROJECT = """\
[project]
name = "natpy-e2e-shared"
version = "0.1.0"

[tool.natpy]
main = "sharedhello"
target = "host"
default-variant = "app"

[tool.natpy.variants.app]
linkage = "shared"
runtime-files = ["native/extra.dat"]

[tool.natpy.variants.nodeploy]
inherits = "app"
deploy = false
output = "build/nodeploy/sharedhello"

[tool.natpy.variants.lib]
emit = "shared"
entry-name = "e2e_run"

[tool.natpy.variants.bundle]
emit = "library"
linkage = "shared"
publish = false

[tool.natpy.variants.android]
emit = "shared"
target = "android-x86_64"
"""


def check_29_shared_linkage(ctx: Context) -> str:
    """`linkage`, `deploy`, `runtime-files` and `emit = "shared"` (project-config.md section 4.1, shared-libraries.md):
    a shared program gets the stdlib's library and its run-time file beside it, `deploy = false` places neither, a
    shared variant reports its library as a `shared` artifact named as natpy names it, with its C header beside it, and
    a shared library variant is a `-shared` bundle."""
    project = ctx.work / "shared_linkage"
    (project / "src").mkdir(parents=True)
    (project / "native").mkdir()
    (project / "src" / "sharedhello.py").write_text("def __main__() -> int:\n    return 7\n", encoding="utf-8")
    (project / "native" / "extra.dat").write_text("extra\n", encoding="utf-8")
    (project / "pyproject.toml").write_text(SHARED_PYPROJECT, encoding="utf-8", newline="\n")

    listed = {entry["name"]: entry for entry in ctx.list_variants(project)["variants"]}
    for name in ("app", "lib", "bundle"):
        expect_eq(listed[name]["linkage"], "shared", f"{name}.linkage")
        expect(listed[name]["flavor"].endswith("-shared"), f"{name}.flavor is {listed[name]['flavor']!r}")
    # An Android library holds the static bundles it uses (shared-libraries.md section 3f).
    expect_eq(listed["android"]["linkage"], "static", "android.linkage")
    expect(not listed["android"]["flavor"].endswith("-shared"), f"android.flavor is {listed['android']['flavor']!r}")

    proc = ctx.natpy("--project", project, "--variant", "app", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant app exited {proc.returncode}", proc)
    output = project / listed["app"]["output"]
    program = next((p for p in (output, Path(str(output) + ".exe")) if p.is_file()), None)
    expect(program is not None, f"the app binary was not written to {output}", proc)
    expect_eq(run_program(program).returncode, 7, "exit code of the shared program")
    beside = sorted(p.name for p in program.parent.iterdir())
    expect("extra.dat" in beside and any("natpy_stdlib" in name for name in beside),
           f"the runtime file and the stdlib's library are not beside the program: {beside}")

    proc = ctx.natpy("--project", project, "--variant", "nodeploy", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant nodeploy exited {proc.returncode}", proc)
    placed = sorted(p.name for p in (project / "build" / "nodeploy").iterdir())
    expect(not any(name == "extra.dat" or "natpy_stdlib" in name for name in placed),
           f"deploy = false placed files beside the program: {placed}")

    proc = ctx.natpy("--project", project, "--variant", "lib", "--error-format", "json", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant lib exited {proc.returncode}", proc)
    artifacts = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith('{"type":"artifact"')]
    shared = [Path(a["path"]) for a in artifacts if a["kind"] == "shared"]
    expect(len(shared) == 1 and shared[0].is_file(), f"the shared variant reported {artifacts}", proc)
    expect_eq(shared[0], project / listed["lib"]["output"], "the shared library is where --list-variants says")
    header = shared[0].parent / "natpy_natpy_e2e_shared.h"
    expect(header.is_file() and "e2e_run(int argc, char** argv)" in header.read_text(encoding="utf-8"),
           f"no C header declaring e2e_run beside {shared[0]}", proc)

    proc = ctx.natpy("--project", project, "--variant", "bundle", cwd=ctx.work)
    expect(proc.returncode == 0, f"building variant bundle exited {proc.returncode}", proc)
    bundles = list((project / listed["bundle"]["output"]).glob("*.natpylib"))
    expect(len(bundles) == 1, f"no single bundle below {listed['bundle']['output']}: {bundles}", proc)
    manifest = json.loads((bundles[0] / "natpylib-manifest.json").read_text(encoding="utf-8"))
    expect_eq(manifest["compat"].get("linkage"), "shared", "the bundle's compat.linkage")
    return ("linkage = shared: the program ran (7) beside the stdlib's library and extra.dat; deploy = false placed "
            "neither; emit = shared reported its library as a shared artifact with natpy_<lib>.h declaring e2e_run; "
            "a library variant made a -shared bundle")


STALE_PYPROJECT = """\
[project]
name = "natpy-e2e-stale"
version = "1.0"

[tool.natpy]
emit = "library"
target = "@HOST_TARGET@"
backends = ["gc"]
"""


def check_30_stale_bundles(ctx: Context) -> str:
    """A bundle of another version in a backend's directory (project-config.md section 6): one left there before the
    build is removed, and one that appears while the child builds (the child of an aborted earlier build, still
    running) is never taken for this build's bundle."""
    project = ctx.work / "stale_bundles"
    (project / "src").mkdir(parents=True)
    (project / "src" / "stalelib.py").write_text("def answer() -> int:\n    return 42\n", encoding="utf-8", newline="\n")
    (project / "pyproject.toml").write_text(STALE_PYPROJECT, encoding="utf-8", newline="\n")
    ctx.substitute(project / "pyproject.toml")
    listed = ctx.list_variants(project)["variants"][0]
    output = project / listed["output"]
    backend_dir = project / "build" / "natpy" / listed["name"] / "gc"

    def bundle(directory: Path, version: str) -> Path:
        return directory / f"natpy_e2e_stale-{version}+{listed['flavor']}.natpylib"

    def build(version: str, *extra: str, flags: bool = True, env: dict | None = None) -> None:
        proc = ctx.natpy("--project", project, "--lib-version", version, *extra, cwd=ctx.work, flags=flags, env=env)
        expect(proc.returncode == 0, f"building version {version} exited {proc.returncode}", proc)
        expect((bundle(output, version) / "natpylib-manifest.json").is_file(),
               f"no merged bundle {bundle(output, version).name}", proc)
        manifest = json.loads((bundle(output, version) / "natpylib-manifest.json").read_text(encoding="utf-8"))
        expect_eq(manifest.get("version"), version, "the merged bundle's manifest version", proc)

    build("1.0.post5")
    # Left by a build that stopped before it recorded its state: removed before the child runs.
    shutil.copytree(bundle(backend_dir, "1.0.post5"), bundle(backend_dir, "1.0.post4"))
    build("1.0.post6")
    leftover = sorted(p.name for p in backend_dir.glob("*.natpylib"))
    expect_eq(leftover, [bundle(backend_dir, "1.0.post6").name], "the bundles in the backend directory")

    if sys.platform == "win32":
        return "a bundle left before the build was removed (a bundle appearing during the build: POSIX only)"
    # A compiler that drops a bundle of another version into the backend's directory on every call, the way the child
    # of an aborted build still running there would.
    real_cxx = ctx.args.cxx or shutil.which("clang++")
    expect(real_cxx is not None, "no C++ compiler to wrap (--cxx or clang++ on PATH)")
    wrapper = ctx.work / "stale_cxx.sh"
    wrapper.write_text(f'#!/bin/sh\nmkdir -p "$NATPY_E2E_STALE_BUNDLE"\nexec "{real_cxx}" "$@"\n', encoding="utf-8",
                       newline="\n")
    wrapper.chmod(0o755)
    env = dict(ctx.env)
    env["NATPY_E2E_STALE_BUNDLE"] = str(bundle(backend_dir, "1.0.post3"))
    flags = [flag for flag in toolchain_flag(ctx.args) if flag not in ("--cxx", ctx.args.cxx)]
    build("1.0.post7", *flags, "--cxx", wrapper, flags=False, env=env)
    expect(bundle(backend_dir, "1.0.post3").is_dir(), "the wrapped compiler did not plant its bundle")
    return ("a bundle left before the build was removed; a bundle of another version that appeared while the child "
            "built was not taken for the build's own")


# ---------------------------------------------------------------------------------------------------------------
# Check 31 -- source root precedence
# ---------------------------------------------------------------------------------------------------------------

ROOTS_PYPROJECT = """\
[project]
name = "natpy-e2e-roots"
version = "0.1.0"

[tool.natpy]
main = "rootsmain"
target = "host"

[tool.natpy.variants.base]
source-paths = ["src"]

[tool.natpy.variants.overlaid]
source-paths = ["overlay", "src"]

[tool.natpy.variants.inputs]
source-paths = ["overlay", "src"]
inputs = ["src", "overlay"]

[tool.natpy.variants.last]
source-paths = ["src", "overlay"]
"""


def check_31_source_roots(ctx: Context) -> str:
    """The earliest source root that has a module wins (cli.md section 1), in project mode and on the classic command
    line, whatever the order of the inputs. Each file returns what it is, so `-c` output tells which one was taken."""
    project = ctx.work / "roots"
    for name, text in (
        ("src/rootsmain.py", "from pkg.setting import value\n\n\ndef __main__() -> int:\n    return value()\n"),
        ("src/pkg/setting.py", "def value() -> int:\n    return 111\n"),
        ("overlay/pkg/setting.py", "def value() -> int:\n    return 222\n"),
        ("pyproject.toml", ROOTS_PYPROJECT),
    ):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def taken(out: Path, proc: subprocess.CompletedProcess, label: str) -> int:
        expect(proc.returncode == 0, f"{label}: natpy exited {proc.returncode}", proc)
        text = "".join(p.read_text(encoding="utf-8") for p in out.rglob("setting.cpp"))
        found = [n for n in (111, 222) if f"return {n};" in text]
        expect(len(found) == 1, f"{label}: the emitted module holds {found}", proc)
        return found[0]

    for variant, expected in (("base", 111), ("overlaid", 222), ("inputs", 222), ("last", 111)):
        proc = ctx.natpy("--project", project, "--variant", variant, "-c", cwd=ctx.work)
        expect_eq(taken(project / "build" / "natpy" / variant, proc, variant), expected, f"variant {variant}")

    src, overlay = project / "src", project / "overlay"
    for index, (roots, inputs, expected) in enumerate((
        ((overlay, src), (src, overlay), 222),
        ((src, overlay), (src, overlay), 111),
        ((src, overlay), (overlay, src), 111),
        ((overlay, src), ("rootsmain", "pkg.setting"), 222),
        ((overlay, src), (src / "rootsmain.py", src / "pkg" / "setting.py", overlay / "pkg" / "setting.py"), 222),
    )):
        out = ctx.work / "roots_classic" / str(index)
        proc = ctx.natpy("-c", *(a for r in roots for a in ("-I", r)), "--out-dir", out, *inputs, cwd=ctx.work)
        expect_eq(taken(out, proc, f"classic {index}"), expected, f"classic invocation {index}")
    return "the earliest source root wins in 4 variants and 5 classic invocations, whatever the order of the inputs"


CHECKS = [
    (1, check_1_app_variants),
    (2, check_2_list_variants),
    (3, check_3_config_error),
    (4, check_4_usage_errors),
    (5, check_5_library_a_wheels),
    (6, check_6_fake_venv),
    (7, check_7_library_b),
    (8, check_8_classic_cross_library),
    (9, check_9_consumer),
    (10, check_10_missing_export_variable),
    (11, check_11_unserved_target),
    (12, check_12_real_uv),
    (13, check_13_stdlib_variants),
    (14, check_14_objective_c),
    (15, check_15_deep_venv),
    (16, check_16_uv_project),
    (17, check_17_env_script),
    (18, check_18_file_groups),
    (19, check_19_git_version),
    (20, check_20_check_lock),
    (21, check_21_flavor_extras),
    (22, check_22_exported_compile_settings),
    (23, check_23_entry_name),
    (24, check_24_published_recipes),
    (25, check_25_recipe_errors),
    (26, check_26_stdlib_recipes),
    (27, check_27_visual_studio),
    (28, check_28_visual_studio_consoles),
    (29, check_29_shared_linkage),
    (30, check_30_stale_bundles),
    (31, check_31_source_roots),
]


# The earlier checks whose results a check builds on.
PREREQUISITES = {6: (5,), 7: (5, 6), 8: (5, 6), 9: (5, 6, 7), 10: (5, 6, 7), 11: (5, 6, 7), 12: (5, 7),
                 15: (5, 6, 7), 16: (5, 7), 20: (16,), 21: (5, 6, 7), 22: (5, 6, 7), 24: (5, 6), 25: (5, 6)}


# The script's independent parts (`--part K/4`), each run with its prerequisites in a work directory of its own; split
# so that each takes a similar time.
PARTS = ((5, 6, 7, 8, 9, 10, 11, 15, 21, 22), (12, 16, 20, 24, 25), (1, 2, 3, 4, 13, 14, 17, 18, 19, 23),
         (26, 27, 28, 29, 30, 31))
assert sorted(n for part in PARTS for n in part) == [n for n, _ in CHECKS], "every check belongs to exactly one part"


def selected_checks(only: str | None) -> list[tuple[int, object]]:
    """All checks, or the numbers of `--only` (e.g. `9,12`) with the checks they need, transitively."""
    if not only:
        return CHECKS
    wanted: set[int] = set()
    pending = [int(item) for item in only.split(",")]
    while pending:
        number = pending.pop()
        if number not in wanted:
            wanted.add(number)
            pending.extend(PREREQUISITES.get(number, ()))
    unknown = wanted - {number for number, _ in CHECKS}
    if unknown:
        raise SystemExit(f"--only: no such check: {sorted(unknown)}")
    return [(number, check) for number, check in CHECKS if number in wanted]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    parser.add_argument("--only", help="comma-separated check numbers to run (plus the checks they build on), for "
                                       "iterating on one failure; the harness runs every check")
    args = parser.parse_args(argv)
    part = selected_part(args, len(PARTS))
    if part is not None:
        if args.only:
            parser.error("--part and --only exclude each other")
        args.only = ",".join(str(n) for n in PARTS[part])

    ctx = Context(args)
    fs_rmtree(ctx.work)  # the previous run's venv passes the legacy path limit, which reset_workdir cannot delete
    reset_workdir(ctx.work)
    ctx.prepare_fixtures()

    print(f"[{TAG}] host target {ctx.host_target} (extra {ctx.host_extra}), flavor {ctx.flavor}, "
          f"export flag {ctx.export_flag}, work directory {ctx.work}"
          + (f" (moved from {ctx.relocated_from}, which is too deep for the Windows tools)" if ctx.relocated_from else ""),
          flush=True)
    passed = skipped = failed = 0
    for number, check in selected_checks(args.only):
        try:
            message = check(ctx)
            print(f"PASS {number}: {message}", flush=True)
            passed += 1
        except CheckSkipped as reason:
            print(f"SKIP {number}: {reason}", flush=True)
            skipped += 1
        except CheckFailure as reason:
            print(f"FAIL {number}: {reason}", flush=True)
            failed += 1
        except Exception as error:  # a defect of this script or an unexpected shape of natpy's output
            traceback.print_exc()
            print(f"FAIL {number}: unexpected {type(error).__name__}: {error}", flush=True)
            failed += 1

    verdict = "FAIL" if failed else "PASS"
    print(f"{verdict}: project mode end to end -- {passed} passed, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
