#!/usr/bin/env python3
"""C and C++ hosts of NatPy libraries, shared ones mostly, end to end (docs/04-compiler-internals/shared-libraries.md §3d), on both
memory backends. The hosts are tests/native/shared_host/; the libraries tests/multi/shared_host_lib/ (hostlib) and
tests/multi/shared_host_fail/ (hostfail, whose module initialization raises).

- `--emit shared --main hostlib.core --entry-name hostlib_run` writes the library, its C header and the stdlib's
  runtime files into one directory. A C host linked against it starts it twice, runs its program body through the
  renamed entry function (sys.argv is the host's) and ends both starts; the library initializes once.
- hostfail, built into the same directory with `--main` and `--entry-name hostfail_run`, fails in its entry function,
  which reports the error once on stderr; its init, and hostlib's, then return 1 -- the failure is the process's -- and
  the host carries on.
- `--emit library --linkage shared --main hostlib.core` builds hostlib as a bundle. A host that never links it loads
  it from a worker thread that then exits, starts it from eight threads at once and runs its program body, whose
  collector work outlives the loading thread, as `natpy_hostlib_main`. A C++ host compiled and linked with what
  `natpy --host-flags-json` prints calls its functions through the module header.
- `--emit static` archives hostlib. A C++ host links the archive with what `natpy --host-flags-json` prints for the
  stdlib, and starts, uses and ends the runtime itself (modules.md §6.6).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import linker
from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, run_cmd, short_work_directory, toolchain_flag
from native_shared import RUN_TIMEOUT_SECONDS, default_cxx

HOST_LIB = REPO_ROOT / "tests" / "multi" / "shared_host_lib"
FAIL_LIB = REPO_ROOT / "tests" / "multi" / "shared_host_fail"
HOSTS = REPO_ROOT / "tests" / "native" / "shared_host"
TAG = "test_shared_host_e2e"
EXE = ".exe" if sys.platform == "win32" else ""


# The deepest files below the work directory are the emitted C++ of a library build (`no_gc/bundle/out/...`), about 100 characters down; the margin covers longer names on other toolchains
# (short_work_directory).
WORK_DIRECTORY_DEPTH = 140

def library_files(args, base: str) -> tuple[str, str]:
    """The (library, file a host links) names natpy gives the shared library `base` (shared-libraries.md §3b)."""
    if sys.platform == "win32":
        return (f"{base}.dll", f"{base}.lib") if args.windows_toolchain in ("msvc", "clang-cl") else (
            f"lib{base}.dll", f"lib{base}.dll.a")
    name = f"lib{base}.dylib" if sys.platform == "darwin" else f"lib{base}.so"
    return name, name


def compile_host(args, source: Path, exe: Path, compile_flags: list[str], link: list[str]) -> bool:
    """Builds `source` (C or C++ by extension) into `exe` with the compiler natpy uses."""
    cxx = args.cxx or default_cxx(args.windows_toolchain)
    c_language = source.suffix == ".c"
    if args.windows_toolchain == "msvc":
        language = [] if c_language else ["/EHsc", "/std:c++20"]
        # --host-flags' link arguments are the linker's (shared-libraries.md §3d).
        command = [cxx, "/nologo", "/MD", *language, *compile_flags, str(source), f"/Fe:{exe}", "/link", *link]
    elif args.windows_toolchain == "clang-cl":
        # The MSVC target and CRT, which --host-flags' own lists repeat for a C++ host.
        language = ["-x", "c"] if c_language else ["-std=c++20"]
        target = ["--target=x86_64-pc-windows-msvc", "-fms-runtime-lib=dll"]
        command = [cxx, *target, *language, *compile_flags, str(source), "-x", "none", "-fuse-ld=lld", *link, "-o",
                   str(exe)]
    else:
        language = ["-x", "c"] if c_language else ["-std=c++20"]
        system = ["-ldl"] if sys.platform.startswith("linux") else []
        command = [cxx, *language, *compile_flags, str(source), "-x", "none", *linker.CXX_FLAGS, *link, "-pthread", *system, "-o",
                   str(exe)]
    print(f"[{TAG}] running: " + " ".join(command))
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=exe.parent)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        print(f"FAIL: compiling {source.name}")
    return proc.returncode == 0


def run_host(exe: Path, *arguments: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([str(exe), *arguments], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=RUN_TIMEOUT_SECONDS, cwd=str(REPO_ROOT.anchor or "/"))
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess([str(exe)], -1, "", f"timed out after {RUN_TIMEOUT_SECONDS} s\n")


def check_lines(failures: list[str], what: str, proc: subprocess.CompletedProcess, expected: list[str]) -> None:
    """The host printed exactly `expected`, in any order: the library and the host write stdout through their own
    buffers."""
    lines = proc.stdout.replace("\r\n", "\n").splitlines()
    if proc.returncode != 0 or sorted(lines) != sorted(expected):
        failures.append(f"{what}: exit {proc.returncode}, printed {lines!r}, expected {expected!r} in any order; "
                        f"stderr {proc.stderr[-2000:]!r}")


def link_bare(args, directory: Path, link_file: str) -> list[str]:
    """How a C host links a bare shared library in `directory` and finds it beside itself at run time."""
    if args.windows_toolchain in ("msvc", "clang-cl"):
        return [str(directory / link_file)]
    rpath = {"win32": [], "darwin": ["-Wl,-rpath,@loader_path"]}.get(sys.platform, ["-Wl,-rpath,$ORIGIN"])
    return [str(directory / link_file), *rpath]


def include(args, directory: Path) -> list[str]:
    return [f"/I{directory}"] if args.windows_toolchain == "msvc" else [f"-I{directory}"]


def check_bare_libraries(args, work: Path, backend: list[str], suffix: str) -> list[str]:
    failures: list[str] = []
    bare = work / "bare"
    bare.mkdir()
    library, link_file = library_files(args, "hostlib" + suffix)
    proc = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--emit", "shared", "--lib-name", "hostlib",
                    "--main", "hostlib.core", "--entry-name", "hostlib_run", "-I", str(HOST_LIB),
                    "-o", str(bare / library), "--out-dir", str(work / "bare-out"),
                    str(HOST_LIB / "hostlib" / "core.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        return ["--emit shared of hostlib failed"]
    header = bare / "natpy_hostlib.h"
    if not header.is_file() or "hostlib_run(int argc, char** argv)" not in header.read_text(encoding="utf-8"):
        failures.append("no natpy_hostlib.h declaring hostlib_run next to the library")
    if not any("natpy_stdlib" in p.name for p in bare.iterdir()):
        failures.append(f"the stdlib's runtime files are not deployed next to the library: {sorted(bare.iterdir())}")
    exe = bare / f"host_c{EXE}"
    if compile_host(args, HOSTS / "host_c.c", exe, include(args, bare), link_bare(args, bare, link_file)):
        check_lines(failures, "the C host", run_host(exe, "x", "y"),
                    ["hostlib initialized", "init 0 0", "main ['x', 'y'] 42 60000", "run 3", "done"])
    else:
        failures.append("building the C host")

    failing, failing_link = library_files(args, "hostfail" + suffix)
    proc = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--emit", "shared", "--lib-name", "hostfail",
                    "--main", "hostfail.core", "--entry-name", "hostfail_run", "-I", str(FAIL_LIB),
                    "-o", str(bare / failing), "--out-dir", str(work / "failing-out"),
                    str(FAIL_LIB / "hostfail" / "core.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        return failures + ["--emit shared of hostfail failed"]
    exe = bare / f"host_fail{EXE}"
    if compile_host(args, HOSTS / "host_fail.c", exe, include(args, bare),
                    link_bare(args, bare, failing_link) + link_bare(args, bare, link_file)[:1]):
        ran = run_host(exe)
        check_lines(failures, "the failing library's host", ran, ["fail 1 1 1"])
        if (ran.stderr.count("hostfail cannot start") != 1 or
                "hostfail_run: ValueError: hostfail cannot start" not in ran.stderr):
            failures.append(f"the failed start is not reported once, by the entry function, on stderr: "
                            f"{ran.stderr[-2000:]!r}")
    else:
        failures.append("building the failing library's host")
    return failures


def check_bundle_hosts(args, work: Path, backend: list[str], suffix: str) -> list[str]:
    failures: list[str] = []
    out = work / "bundle"
    proc = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--emit", "library", "--linkage", "shared",
                    "--lib-name", "hostlib", "--lib-version", "1.0.0", "--main", "hostlib.core", "-I", str(HOST_LIB),
                    "-o", str(out), "--out-dir", str(out / "out"), str(HOST_LIB / "hostlib" / "core.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        return ["--emit library --linkage shared of hostlib failed"]
    bundle = next(out.glob("hostlib-1.0.0+*.natpylib"))

    query = [*toolchain_flag(args), *backend, "--linkage", "shared", "--lib", str(bundle)]
    proc = run_cmd([args.natpy, "--host-flags-json", *query], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        return failures + ["natpy --host-flags-json failed"]
    flags = json.loads(proc.stdout)
    human = run_cmd([args.natpy, "--host-flags", *query], TAG)
    if human.returncode != 0 or not human.stdout.startswith("compile: "):
        failures.append(f"natpy --host-flags printed {human.stdout!r}")
    library = library_files(args, "hostlib" + suffix)[0]
    if not any(Path(f).name == library for f in flags["runtime"]):
        failures.append(f"--host-flags lists no {library} among the runtime files: {flags['runtime']!r}")

    # Every host runs beside the runtime files, as a program natpy links does (shared-libraries.md §3c).
    hosts = work / "hosts"
    hosts.mkdir()
    for runtime in flags["runtime"]:
        shutil.copy2(runtime, hosts / Path(runtime).name)

    exe = hosts / f"host_dl{EXE}"
    if compile_host(args, HOSTS / "host_dl.cpp", exe, [], []):
        # The first start passes no argv, so sys.argv is the process's own.
        check_lines(failures, "the loading host", run_host(exe, str(hosts / library)),
                    ["hostlib initialized", "loaded 0 concurrent failures 0",
                     f"main [{str(hosts / library)!r}] 42 60000", "run 3", "done"])
    else:
        failures.append("building the loading host")

    exe = hosts / f"host_cpp{EXE}"
    if compile_host(args, HOSTS / "host_cpp.cpp", exe, flags["compile"], flags["link"]):
        check_lines(failures, "the C++ host", run_host(exe), ["hostlib initialized", "add 5 answer 42"])
    else:
        failures.append("building the C++ host with natpy --host-flags")
    return failures


def check_static_host(args, work: Path, backend: list[str]) -> list[str]:
    static = work / "static"
    static.mkdir()
    msvc_names = args.windows_toolchain in ("msvc", "clang-cl") and sys.platform == "win32"
    archive = static / ("hostlib.lib" if msvc_names else "libhostlib.a")
    out = static / "out"
    build = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--emit", "static", "-I", str(HOST_LIB), "-o", str(archive),
                     "--out-dir", str(out), str(HOST_LIB / "hostlib" / "core.py")], TAG)
    query = run_cmd([args.natpy, "--host-flags-json", *toolchain_flag(args), *backend], TAG)
    if build.returncode != 0 or query.returncode != 0:
        print(build.stdout + build.stderr + query.stdout + query.stderr)
        return ["--emit static of hostlib, or --host-flags-json for its host, failed"]
    flags = json.loads(query.stdout)
    exe = static / f"host_static{EXE}"
    if not compile_host(args, HOSTS / "host_static.cpp", exe, [*flags["compile"], *include(args, out)],
                        [str(archive), *flags["link"]]):
        return ["building the static library's host"]
    failures: list[str] = []
    check_lines(failures, "the static library's host", run_host(exe),
                ["hostlib initialized", "add 5 answer 42 churn 300"])
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "shared_host")
    args = parser.parse_args()
    workdir = reset_workdir(short_work_directory(Path(args.workdir).resolve(), WORK_DIRECTORY_DEPTH))
    failures = []
    for backend_name, backend, suffix in (("gc", [], ""), ("no_gc", ["--no-gc"], "_no_gc")):
        work = workdir / backend_name
        work.mkdir()
        found = check_bare_libraries(args, work, backend, suffix) + check_bundle_hosts(args, work, backend, suffix)
        found += check_static_host(args, work, backend)
        failures += [f"[{backend_name}] {failure}" for failure in found]
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: C and C++ hosts start, run and end NatPy shared libraries on both backends: renamed and default entry "
          "functions, repeated, concurrent and failing starts, loading from an exiting thread, --host-flags; and a C++ host a static one")
    return 0


if __name__ == "__main__":
    sys.exit(main())
