#!/usr/bin/env python3
"""Shared scaffolding for the standalone `.natpylib` library-bundle e2e
scripts (test_library_bundle*_e2e.py) -- argparse setup, the natpy-invocation
toolchain flags, subprocess running, and workdir reset all repeated
identically across those scripts before this module existed.

Not part of tests/harness/run_tests.py's own fixture-discovery machinery;
those scripts remain separately invoked (testing.md §8), this module just
removes their copy-pasted skeleton.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# natpy styles a pipe only when a variable forces it (cli.md --color); a script run on its own reads plain output too.
for _name in ("CLICOLOR_FORCE", "FORCE_COLOR"):
    os.environ.pop(_name, None)
os.environ.setdefault("NATPY_VERIFY_IR", "1")  # checks the typed IR of every run (conversion-ir.md §4)

# Diagnostics are UTF-8; a cp1252 console (Windows CI) would otherwise crash the script when it echoes them.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def add_common_args(parser: argparse.ArgumentParser, default_workdir: Path) -> None:
    """--natpy/--cxx/--ar/--windows-toolchain/--workdir, shared by every
    library-bundle e2e script's argparse setup."""
    parser.add_argument("--natpy", required=True, help="path to the natpy executable under test")
    parser.add_argument("--cxx", help="C++ compiler")
    parser.add_argument("--ar", help="Archiver (e.g. llvm-ar) for --emit library")
    parser.add_argument("--windows-toolchain", choices=["mingw", "msvc", "clang-cl"], default=None,
                         help="Windows-only: forwarded to every natpy invocation")
    parser.add_argument("--mode-flags", default="",
                         help="the build mode's -O/-g/-flto flags (run_tests.py's _MODE_FLAGS), so the stdlib flavor "
                              "derived for each natpy invocation is the one this build tree ships")
    parser.add_argument("--workdir", default=str(default_workdir),
                         help="scratch directory for the bundle/consumer build (default: %(default)s)")
    parser.add_argument("--part", default="",
                        help="K/N: run only the K-th of a script's N independent parts (run_tests.py E2E_PARTS runs "
                             "them as separate jobs, each with its own --workdir); every part when omitted")


def selected_part(args, parts: int) -> int | None:
    """The 0-based part `--part K/N` selects, None for all of them. N must be the script's own count of parts, so a
    harness out of step with the script fails instead of silently skipping a part."""
    if not args.part:
        return None
    k, _, n = args.part.partition("/")
    if not (k.isdigit() and n.isdigit()) or int(n) != parts or not 1 <= int(k) <= parts:
        raise SystemExit(f"--part {args.part}: this script has {parts} parts (K/{parts}, K from 1)")
    return int(k) - 1


def toolchain_flag(args, with_mode: bool = True) -> list[str]:
    """--windows-toolchain/--cxx/--ar (and the build mode's flags), forwarded to every natpy invocation."""
    r = list(args.mode_flags.split()) if with_mode and args.mode_flags else []
    if args.windows_toolchain:
        r.extend(["--windows-toolchain", args.windows_toolchain])
    if args.cxx:
        r.extend(["--cxx", args.cxx])
    if args.ar:
        r.extend(["--ar", args.ar])
    return r


def run_cmd(cmd: list[str], tag: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    print(f"[{tag}] running: " + " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def run_binary(path: Path, env: dict[str, str] | None = None,
               timeout: float | None = None) -> subprocess.CompletedProcess:
    """Runs `path`; one still running after `timeout` seconds is killed and reported as exit code -1."""
    try:
        return subprocess.run([str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                              timeout=timeout)
    except subprocess.TimeoutExpired as e:
        partial = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return subprocess.CompletedProcess([str(path)], -1, partial, f"timed out after {timeout} s\n")


def short_work_directory(requested: Path, depth: int) -> Path:
    """`requested`, or on Windows a short directory of the temporary directory when the files a script writes `depth`
    characters below `requested` would pass the 259 characters plain Win32 paths stop at (link.exe, cl.exe and uv
    open them that way; a CI workspace on a network share is that deep). The name follows `requested`, so two runs
    with different work directories never share one."""
    if os.name != "nt" or len(str(requested)) + depth <= 259:
        return requested
    digest = hashlib.sha1(str(requested).lower().encode("utf-8")).hexdigest()[:8]
    return Path(tempfile.gettempdir()) / "natpy-e2e" / digest


def discard_short_work_directory(requested: Path, workdir: Path) -> None:
    """Deletes `workdir` when short_work_directory moved it out of `requested`: deleting the CI workspace does not
    reach the temporary directory, so a kept one would outlive every workspace that ever ran the script."""
    if workdir != requested:
        shutil.rmtree(workdir, ignore_errors=True)


def reset_workdir(workdir: Path) -> Path:
    """Reset (not just create) so a previous failed run's partial bundle/
    consumer-src can never be mistaken for this run's output -- unlike
    fixture emit dirs elsewhere in the harness, these scripts' file names
    are fixed (mypkg-1.0.0.natpylib, consumer-src, ...), so staleness here
    would be silent rather than caught by a content-hash mismatch."""
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    return workdir


def lib_args(bundle_name: Path) -> list[str]:
    """`--emit library` naming flags for a bundle called `<name>-<version>` (`-o` is the parent directory)."""
    name, version = bundle_name.name.rsplit("-", 1)
    return ["--lib-name", name, "--lib-version", version, "-o", str(bundle_name.parent)]


def bundle_path(bundle_name: Path, flavor: str = "o0") -> Path:
    """The bundle directory `--emit library` writes: `<name>-<version>+<flavor>.natpylib` next to `bundle_name`."""
    return bundle_name.parent / f"{bundle_name.name}+{flavor}.natpylib"


def norm_name(text: str) -> str:
    """PEP 503/685 normalization: what a distribution name or an extra becomes."""
    return re.sub(r"[-_.]+", "-", text).lower()


def recipe_tables(pyproject: Path, names: tuple[str, ...]) -> str:
    """The `[tool.natpy.recipes.<name>]` tables of `pyproject`, as written."""
    tables: dict[str, list[str]] = {}
    current = None
    for line in pyproject.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            header = line.strip()
            current = header[len("[tool.natpy.recipes."):-1] if header.startswith("[tool.natpy.recipes.") else None
            if current in names:
                tables[current] = []
            else:
                current = None
        if current is not None:
            tables[current].append(line)
    missing = [name for name in names if name not in tables]
    if missing:
        raise RuntimeError(f"{pyproject} has no recipe {missing}")
    return "\n\n".join("\n".join(tables[name]).rstrip() for name in names) + "\n"


def clang_cl_cxx() -> str:
    """The clang++ natpy's `--windows-toolchain clang-cl` autodetects (locate_toolchain, src/backend/cxx_invoke.cpp):
    the Clang tools of the Visual Studio whose environment is active (`VCINSTALLDIR`), else those of the newest Visual
    Studio with the "C++ Clang Compiler for Windows" component; a bare `clang++` when neither has one."""
    def under(vc_dir: Path) -> Path | None:
        candidate = vc_dir / "Tools" / "Llvm" / "x64" / "bin" / "clang++.exe"
        return candidate if candidate.is_file() else None

    if os.environ.get("VCINSTALLDIR") and (found := under(Path(os.environ["VCINSTALLDIR"]))) is not None:
        return str(found)
    program_files = os.environ.get("ProgramFiles(x86)")
    vswhere = Path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe" if program_files else None
    if vswhere is not None and vswhere.is_file():
        query = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                                "Microsoft.VisualStudio.Component.VC.Llvm.Clang", "-property", "installationPath",
                                "-utf8"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        install = query.stdout.strip().splitlines()[0] if query.stdout.strip() else ""
        if install and (found := under(Path(install) / "VC")) is not None:
            return str(found)
    return "clang++"


def host_target(windows_toolchain: str | None) -> str:
    """The target label natpy uses for `target = "host"` and for the stdlib slot of a dev tree
    (project-config.md section 4.2)."""
    if sys.platform == "darwin":
        return "macos-universal"
    if sys.platform == "win32":
        return {"msvc": "windows-x86_64-msvc", "clang-cl": "windows-x86_64-clangcl"}.get(
            windows_toolchain or "", "windows-x86_64-gnu")
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "linux-x86_64"
    if machine in ("aarch64", "arm64"):
        return "linux-arm64"
    raise RuntimeError(f"natpy names a Linux triple for x86_64 and arm64 only, not {machine!r}")


def tree_stdlib_flavor(natpy: str) -> str:
    """The static flavor of the stdlib bundles next to the natpy binary under test (a dev tree ships it and its
    `-shared` twin). It follows the LAST '+' of the directory name: a PEP 440 local version holds a '+' of its own."""
    exe = Path(natpy).resolve()
    for root in (exe.parent.parent / "stdlib" / "bundles", exe.parent.parent / "lib" / "natpy" / "stdlib"):
        for bundle in sorted(root.glob("natpy_stdlib-*+*.natpylib")):
            flavor = bundle.name.rsplit("+", 1)[1][: -len(".natpylib")]
            # The tree also ships the shared twin of its flavor (shared-libraries.md); the static one is the default.
            if not flavor.endswith("-shared"):
                return flavor
    raise RuntimeError(f"no stdlib bundle found next to {natpy}")


def tree_stdlib_bundle(natpy: str, flavor: str) -> Path:
    """The stdlib bundle of `flavor` next to the natpy binary under test."""
    exe = Path(natpy).resolve()
    for root in (exe.parent.parent / "stdlib" / "bundles", exe.parent.parent / "lib" / "natpy" / "stdlib"):
        for bundle in root.glob(f"natpy_stdlib-*+{flavor}.natpylib"):
            return bundle
    raise RuntimeError(f"no stdlib bundle of flavor {flavor} found next to {natpy}")
