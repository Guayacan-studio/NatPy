"""Builds and runs hand-written C++ as shared libraries plus an executable, with the compiler natpy uses.

A program here is a directory holding `<library>.cpp` per shared library and `main.cpp`; each library's source defines
its own export macro. The executable links the linked libraries and may load the others itself at run time, from its
own directory. It is built once per
build -- by default three: -O0; -O2 with the section GC and identical-code folding natpy links with
(src/backend/section_gc.h); -O3 with LTO -- and each executable must exit 0 (shared-libraries.md §2).

A build is named `<base>[-nortti | -rtti=<unit>+<unit>...][-x86_64]`: the base sets the optimization; `-nortti`
compiles every unit without C++ RTTI, the way natpy compiles its own TUs; `-rtti=` keeps it only in the listed units
(library names, or `main`), so a thrower and a catcher disagree; `-x86_64` builds for x86_64 on an arm64 Mac, which
runs it under Rosetta.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import linker
from bundle_e2e_common import clang_cl_cxx, reset_workdir, run_binary
from child_process import run_captured

BUILDS = ("O0", "O2", "O3-lto")
NORTTI_BUILD = "O2-nortti"
# A program that deadlocks (a stuck collector, a thread never joined) fails its build instead of hanging the run.
RUN_TIMEOUT_SECONDS = 600
X86_64_PROBE_SECONDS = 20


@dataclass(frozen=True)
class Build:
    base: str
    rtti_units: frozenset[str] | None  # None: every unit keeps RTTI
    arch: str | None

    @staticmethod
    def parse(name: str) -> "Build":
        arch = None
        if name.endswith("-x86_64"):
            name, arch = name.removesuffix("-x86_64"), "x86_64"
        rtti_units: frozenset[str] | None = None
        if name.endswith("-nortti"):
            name, rtti_units = name.removesuffix("-nortti"), frozenset()
        elif "-rtti=" in name:
            name, units = name.split("-rtti=", 1)
            rtti_units = frozenset(units.split("+"))
        return Build(name, rtti_units, arch)

    def rtti(self, unit: str) -> bool:
        return self.rtti_units is None or unit in self.rtti_units


def x86_64_problem(workdir: Path) -> str:
    """Why this Mac cannot run an x86_64 program built just now, or "" when it can. The program is new each time: Rosetta
    may still run what it translated before and never finish translating anything else."""
    workdir.mkdir(parents=True, exist_ok=True)
    source, program = workdir / "probe.c", workdir / f"probe-{time.time_ns()}"
    source.write_text(f"const char stamp[] = \"{program.name}\";\nint main(void) {{ return stamp[0] != 'p'; }}\n",
                      encoding="utf-8")
    build = subprocess.run(["/usr/bin/clang", "-arch", "x86_64", str(source), "-o", str(program)], capture_output=True,
                           text=True)
    if build.returncode != 0:
        return "clang builds no x86_64 program: " + build.stderr.strip().split("\n")[0]
    try:
        return "" if run_captured([str(program)], X86_64_PROBE_SECONDS).returncode == 0 else "an x86_64 program fails"
    except subprocess.TimeoutExpired:
        return f"a new x86_64 program does not start in {X86_64_PROBE_SECONDS} s (Rosetta)"
    except OSError as error:
        return f"an x86_64 program does not start: {error}"


def default_cxx(windows_toolchain: str | None) -> str:
    """The compiler natpy picks when given none (locate_toolchain, src/backend/cxx_invoke.cpp)."""
    if windows_toolchain == "msvc":
        return "cl"
    if windows_toolchain == "clang-cl":
        return clang_cl_cxx()
    return "/usr/bin/clang++" if sys.platform == "darwin" else "clang++"


def _msvc_commands(cxx: str, build: Build, out: Path, sources: Path, include_dirs: list[Path],
                   libraries: list[tuple[str, list[str]]], loaded: list[tuple[str, list[str]]]) -> list[list[str]]:
    compile_flags = {"O0": ["/Od"], "O2": ["/O2", "/Gy", "/Gw"], "O3-lto": ["/O2", "/Gy", "/Gw", "/GL"]}[build.base]
    link_flags = {"O0": ["/OPT:NOREF", "/OPT:NOICF"], "O2": ["/OPT:REF", "/OPT:ICF"], "O3-lto": ["/OPT:REF", "/OPT:ICF", "/LTCG"]}[build.base]
    common = [cxx, "/nologo", "/EHsc", "/std:c++20", "/permissive-", "/Zc:__cplusplus", "/MD", *compile_flags,
              *(f"/I{d}" for d in include_dirs)]

    def rtti(on: bool) -> list[str]:
        return [] if on else ["/GR-"]

    commands = []
    for name, deps in libraries + loaded:
        commands.append(common + rtti(build.rtti(name)) +
                        ["/LD", str(sources / f"{name}.cpp"), *(str(out / f"{d}.lib") for d in deps),
                         f"/Fe:{out / (name + '.dll')}", "/link", f"/IMPLIB:{out / (name + '.lib')}", *link_flags])
    commands.append(common + rtti(build.rtti("main")) +
                    [str(sources / "main.cpp"), *(str(out / f"{n}.lib") for n, _ in reversed(libraries)),
                     f"/Fe:{out / 'main.exe'}", "/link", *link_flags])
    return commands


def _gnu_commands(cxx: str, build: Build, out: Path, sources: Path, include_dirs: list[Path],
                  libraries: list[tuple[str, list[str]]], loaded: list[tuple[str, list[str]]]) -> list[list[str]]:
    version = subprocess.run([cxx, "--version"], capture_output=True, text=True).stdout
    clang = "clang" in version
    lto = "-flto=thin" if clang else "-flto"
    compile_flags = {"O0": ["-O0"], "O2": ["-O2"], "O3-lto": ["-O3", lto]}[build.base]
    link_flags = linker.CXX_FLAGS + ([lto] if build.base == "O3-lto" else [])
    if build.base != "O0" and sys.platform in ("darwin", "win32"):
        # natpy's section GC applies to Apple ld and LLVM-mingw's lld (LinkerStyle, src/backend/section_gc.h).
        compile_flags += ["-ffunction-sections", "-fdata-sections"]
        link_flags += ["-Wl,-dead_strip"] if sys.platform == "darwin" else ["-Wl,--gc-sections", "-Wl,--icf=all"]
    arch = ["-arch", build.arch] if build.arch else []
    common = [cxx, "-std=c++20", "-pthread", *arch, *compile_flags, *(f"-I{d}" for d in include_dirs)]

    def rtti(on: bool) -> list[str]:
        return [] if on else ["-fno-rtti"]

    commands = []
    for name, deps in libraries + loaded:
        if sys.platform == "win32":
            output, extra = out / f"{name}.dll", [f"-Wl,--out-implib,{out / ('lib' + name + '.dll.a')}"]
        elif sys.platform == "darwin":
            output, extra = out / f"lib{name}.dylib", [f"-Wl,-install_name,@rpath/lib{name}.dylib"]
        else:
            output, extra = out / f"lib{name}.so", ["-fPIC", f"-Wl,-soname,lib{name}.so"]
        commands.append(common + rtti(build.rtti(name)) +
                        ["-shared", *extra, str(sources / f"{name}.cpp"), f"-L{out}",
                         *(f"-l{d}" for d in deps), *link_flags, "-o", str(output)])
    rpath = {"win32": [], "darwin": ["-Wl,-rpath,@loader_path"]}.get(sys.platform, ["-Wl,-rpath,$ORIGIN"])
    dl = [] if sys.platform in ("win32", "darwin") else ["-ldl"]
    # An executable keeps its weak typeinfo dynamic, so the loader merges it with the libraries' copies: ld64's LTO
    # otherwise internalizes it and exceptions from a library miss the executable's handlers (shared-libraries.md I3).
    export_dynamic = {"win32": [], "darwin": ["-Wl,-export_dynamic"]}.get(sys.platform, ["-Wl,--export-dynamic"])
    exe = out / ("main.exe" if sys.platform == "win32" else "main")
    commands.append(common + rtti(build.rtti("main")) +
                    [str(sources / "main.cpp"), f"-L{out}", *(f"-l{n}" for n, _ in reversed(libraries)), *rpath,
                     *export_dynamic, *dl, *link_flags, "-o", str(exe)])
    return commands


def _clang_msvc_commands(cxx: str, build: Build, out: Path, sources: Path, include_dirs: list[Path],
                         libraries: list[tuple[str, list[str]]],
                         loaded: list[tuple[str, list[str]]]) -> list[list[str]]:
    """clang-cl's command lines: natpy's clang++ for the MSVC target (build_cxx_argv), linking with lld-link and naming
    its libraries the MSVC way."""
    compile_flags = {"O0": ["-O0"], "O2": ["-O2"], "O3-lto": ["-O3", "-flto=thin"]}[build.base]
    link_flags = {"O0": ["-Wl,/OPT:NOREF", "-Wl,/OPT:NOICF"], "O2": ["-Wl,/OPT:REF", "-Wl,/OPT:ICF"],
                  "O3-lto": ["-flto=thin", "-Wl,/OPT:REF", "-Wl,/OPT:ICF"]}[build.base]
    if build.base != "O0":
        compile_flags += ["-ffunction-sections", "-fdata-sections"]
    common = [cxx, "--target=x86_64-pc-windows-msvc", "-fms-runtime-lib=dll", "-std=c++20", *compile_flags,
              *(f"-I{d}" for d in include_dirs)]

    def rtti(on: bool) -> list[str]:
        return [] if on else ["-fno-rtti"]

    commands = []
    for name, deps in libraries + loaded:
        commands.append(common + rtti(build.rtti(name)) +
                        ["-shared", "-fuse-ld=lld", str(sources / f"{name}.cpp"), *(str(out / f"{d}.lib") for d in deps),
                         f"-Wl,/IMPLIB:{out / (name + '.lib')}", *link_flags, "-o", str(out / f"{name}.dll")])
    commands.append(common + rtti(build.rtti("main")) +
                    ["-fuse-ld=lld", str(sources / "main.cpp"), *(str(out / f"{n}.lib") for n, _ in reversed(libraries)),
                     *link_flags, "-o", str(out / "main.exe")])
    return commands


def build_and_run(args, sources: Path, include_dirs: list[Path], libraries: list[tuple[str, list[str]]],
                  label: str, loaded: list[tuple[str, list[str]]] | None = None,
                  builds: tuple[str, ...] = BUILDS) -> bool:
    """Builds `sources` once per `builds` entry under args.workdir and runs each executable; True when all pass.

    `libraries` (linked by the executable) and `loaded` (only built) list (name, dependencies) in build order, each
    name a `<name>.cpp` in `sources`.
    """
    cxx = args.cxx or default_cxx(args.windows_toolchain)
    # Commands run with cwd set to the build directory (cl.exe writes its objects there), so every path is absolute.
    workdir = reset_workdir(Path(args.workdir).resolve())
    sources = sources.resolve()
    include_dirs = [d.resolve() for d in include_dirs]
    commands_for = {"msvc": _msvc_commands, "clang-cl": _clang_msvc_commands}.get(args.windows_toolchain or "",
                                                                                 _gnu_commands)
    ok = True
    for name in builds:
        build = Build.parse(name)
        out = workdir / name
        out.mkdir(parents=True)
        for command in commands_for(cxx, build, out, sources, include_dirs, libraries, loaded or []):
            print(f"[{name}] running: " + " ".join(command))
            proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=out)
            if proc.returncode != 0:
                print(proc.stdout + proc.stderr)
                print(f"FAIL: {name} build of the {label}")
                return False
        proc = run_binary(out / ("main.exe" if os.name == "nt" else "main"), timeout=RUN_TIMEOUT_SECONDS)
        print(f"-- {name} --")
        print(proc.stdout + proc.stderr, end="")
        if proc.returncode != 0:
            ok = False
    return ok
