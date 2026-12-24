#!/usr/bin/env python3
"""Shared libraries end to end (docs/04-compiler-internals/shared-libraries.md), on both memory backends.

Library A (tests/multi/shared_lib_a/) and library B (tests/multi/shared_lib_b/, built against A) are built with
`--emit library --linkage shared`, and the program tests/multi/shared_lib_consumer/ links both and the build tree's
shared stdlib. Checks:
- the bundles: flavor `<opt>-shared`, manifest schema 4 with the slot's `link`/`runtime` files, B's exact dependency
  on A, the C entry header `natpy_<lib>.h`, and an `include/` otherwise identical to a static build's;
- the program's behavior across the three libraries: an exception raised in A and re-raised in B is caught in the
  program; B's subclass of A's class passes isinstance; a generic made in A has the program's descriptor; A's module
  variable written through A is read through B; a thread started in A is joined; cycles of A's finalizable objects
  built in B are collected (only by the collector: the refcounting backend leaks cycles); atexit runs once;
- deployment: the libraries, and the files B and the program load (--runtime-file, which a static library refuses),
  sit next to the program, which runs from another directory with A's and B's bundles moved
  away; the backends' libraries are told apart by the `_no_gc` suffix, and their programs share one directory when
  one run covers both (each backend is a `--part` of its own); a rebuild
  relinks and recopies nothing; --no-deploy places nothing; a build records, for --clean, the libraries it placed and
  none that another program placed in the same directory first;
- on Windows, the stdlib DLL exports something and at most the PE format's 65535 entries (its count is printed);
- a program importing B alone, with A and an unrelated bundle found by --lib-search, links and deploys A (B's
  dependency) and not the unrelated one;
- a shared library runs only with the dependencies it was linked against: B with another version of A, or with A
  rebuilt with other headers, is refused.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, host_target, reset_workdir, run_binary, run_cmd,
                               selected_part, short_work_directory, discard_short_work_directory, toolchain_flag,
                               tree_stdlib_bundle, tree_stdlib_flavor)

LIB_A = REPO_ROOT / "tests" / "multi" / "shared_lib_a"
LIB_B = REPO_ROOT / "tests" / "multi" / "shared_lib_b"
PROGRAM = REPO_ROOT / "tests" / "multi" / "shared_lib_consumer"
PROGRAM_B = REPO_ROOT / "tests" / "multi" / "shared_lib_consumer_b"
STRAY = REPO_ROOT / "tests" / "multi" / "shared_host_lib"
TAG = "test_library_bundle_shared_e2e"


# The deepest files below the work directory are the slot of a bundle copied into a search directory (`no_gc/search/<lib>-<version>+<flavor>.natpylib/
# lib/<target>/no_gc/lib<lib>_no_gc.dll.a`), about 120 characters down; the margin covers longer names on other toolchains
# (short_work_directory).
WORK_DIRECTORY_DEPTH = 140

# A PE export table holds at most 65535 entries (LNK1189 / lld's "too many exported symbols"), the bound the member-level
# export model keeps the stdlib under (shared-libraries.md §3a).
PE_EXPORT_LIMIT = 65535


def pe_export_count(path: Path) -> int:
    """The number of entries of a PE image's export address table, 0 when it has no export directory."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    sections, optional_size = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    directories = optional + (112 if struct.unpack_from("<H", data, optional)[0] == 0x20B else 96)
    export_rva = struct.unpack_from("<I", data, directories)[0]
    if export_rva == 0:
        return 0
    for index in range(sections):
        _, address, raw_size, raw_offset = struct.unpack_from("<IIII", data, optional + optional_size + index * 40 + 8)
        if address <= export_rva < address + raw_size:
            return struct.unpack_from("<I", data, export_rva - address + raw_offset + 20)[0]
    raise ValueError(f"{path}: the export directory lies in no section")


CLASS_OPENING = re.compile(r"\s*(?:class|struct)\s[^;]*\{\s*$")
MEMBER_DECLARATION = re.compile(r"\s+[\w:<>*&, ]+ [\w~]+\(.*\)[ \w]*;$")
# Not a declaration of a member the library's .cpp defines, or one that carries the macro.
MEMBER_EXEMPT = re.compile(r"NATPY_API_|\b(?:using|template|inline|friend|return)\b")


def unexported_members(include: Path) -> list[str]:
    """The members of non-template classes that a library's headers declare without its export macro. A PE image exports
    member by member, so one of these is an undefined symbol for whoever links the library on Windows, and only there."""
    found: list[str] = []
    for header in sorted(include.rglob("*.h")):
        depth, previous = 0, ""
        classes: list[tuple[int, bool]] = []  # the brace depth each open class was found at, and whether it is a template
        for number, line in enumerate(header.read_text(encoding="utf-8").splitlines(), 1):
            if (classes and depth == classes[-1][0] + 1 and not any(template for _, template in classes)
                    and MEMBER_DECLARATION.match(line) and not MEMBER_EXEMPT.search(line) and "= 0;" not in line
                    and not previous.lstrip().startswith("template")):
                found.append(f"{header.relative_to(include)}:{number}: {line.strip()}")
            opens = CLASS_OPENING.match(line) is not None
            if opens:
                classes.append((depth, "template" in line or previous.lstrip().startswith("template")))
            depth += line.count("{") - line.count("}")
            while classes and depth <= classes[-1][0] and not opens:
                classes.pop()
            previous = line if line.strip() else previous
    return found


def expected_output(backend: str) -> str:
    finalized = "100" if backend == "gc" else "0"
    return ("caught b saw from a\nTrue derived\nredefined derived\nTrue 3\ncounter 2\nworker [7]\n"
            f"finalized {finalized}\natexit ran\n")


def build_library(args, work: Path, source: Path, entry: Path, name: str, version: str, backend: list[str],
                  libs: list[Path], linkage: str = "shared", extra: tuple[str, ...] = ()) -> Path | None:
    out = work / f"{name}-{version}-{linkage}"
    command = [args.natpy, *toolchain_flag(args), *backend, "--emit", "library", "--linkage", linkage,
               "--lib-name", name, "--lib-version", version, "-I", str(source), "-o", str(out),
               "--out-dir", str(out / "out"), *(arg for lib in libs for arg in ("--lib", str(lib))), *extra, str(entry)]
    proc = run_cmd(command, TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        print(f"FAIL: building library {name} {version} ({linkage}) failed")
        return None
    return next(out.glob(f"{name}-{version}+*.natpylib"))


def check_backend(args, workdir: Path, backend_name: str) -> list[str]:
    failures: list[str] = []
    backend = ["--no-gc"] if backend_name == "no_gc" else []
    work = workdir / backend_name
    work.mkdir(parents=True)
    a = build_library(args, work, LIB_A, LIB_A / "sharedliba" / "core.py", "sharedliba", "1.0.0", backend, [])
    if a is None:
        return ["library A"]
    # B ships a file it loads at run time (--runtime-file); the program brings one of its own.
    suffix = "_no_gc" if backend_name == "no_gc" else ""
    b_data = work / f"sharedlibb_data{suffix}.dat"
    app_data = work / f"app_data{suffix}.dat"
    b_data.write_text("b\n", encoding="utf-8")
    app_data.write_text("app\n", encoding="utf-8")
    b = build_library(args, work, LIB_B, LIB_B / "sharedlibb" / "ext.py", "sharedlibb", "1.0.0", backend, [a],
                      extra=("--runtime-file", str(b_data)))
    if b is None:
        return ["library B"]
    refused = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--emit", "library", "--lib-name", "staticb",
                       "--runtime-file", str(b_data), "-I", str(LIB_A), "-o", str(work / "refused"),
                       str(LIB_A / "sharedliba" / "core.py")], TAG)
    if refused.returncode != 2 or "--runtime-file needs" not in refused.stdout + refused.stderr:
        failures.append(f"a static library with --runtime-file was not refused (exit {refused.returncode})")

    flavor = tree_stdlib_flavor(args.natpy) + "-shared"
    target = host_target(args.windows_toolchain)
    for bundle, name in ((a, "sharedliba"), (b, "sharedlibb")):
        manifest = json.loads((bundle / "natpylib-manifest.json").read_text(encoding="utf-8"))
        slot = next((t for t in manifest["targets"] if t["platform"] == target), None)
        if manifest["flavor"] != flavor or manifest["schema_version"] != 4 or manifest["compat"].get("linkage") != "shared":
            failures.append(f"{name}: flavor {manifest['flavor']!r}, schema {manifest['schema_version']}, compat "
                            f"{manifest['compat']!r}; expected {flavor!r}, 4, linkage shared")
        if slot is None or not slot.get("link") or not slot.get("runtime"):
            failures.append(f"{name}: the {target} slot lists no link or runtime files: {slot!r}")
        elif not all((bundle / "lib" / target / backend_name / f).is_file() for f in slot["link"] + slot["runtime"]):
            failures.append(f"{name}: a file the slot lists is missing: {slot!r}")
        elif name == "sharedlibb" and b_data.name not in slot["runtime"]:
            failures.append(f"B's slot does not ship its --runtime-file: {slot!r}")
        if not (bundle / "include" / f"natpy_{name}.h").is_file():
            failures.append(f"{name}: no C entry header natpy_{name}.h in include/")
    # B pins what it was compiled and linked against: A and the stdlib, each by version and headers.
    manifest_a = json.loads((a / "natpylib-manifest.json").read_text(encoding="utf-8"))
    manifest_b = json.loads((b / "natpylib-manifest.json").read_text(encoding="utf-8"))
    pinned = {d["name"]: d for d in manifest_b.get("dependencies", [])}
    if (sorted(pinned) != ["natpy_stdlib", "sharedliba"] or pinned["sharedliba"].get("version") != "1.0.0"
            or pinned["sharedliba"].get("headers") != manifest_a.get("headers_fingerprint")
            or not pinned["natpy_stdlib"].get("headers")):
        failures.append(f"B's dependencies are {manifest_b.get('dependencies')!r}; expected sharedliba 1.0.0 with A's "
                        f"headers_fingerprint {manifest_a.get('headers_fingerprint')!r}, and the stdlib")

    # The headers do not vary by linkage (I7): a static build of A ships the same include/, but the C header.
    a_static = build_library(args, work, LIB_A, LIB_A / "sharedliba" / "core.py", "sharedliba", "1.0.0", backend, [],
                             linkage="static")
    if a_static is None:
        return failures + ["static library A"]
    shared_headers = {p.relative_to(a / "include"): p.read_bytes() for p in (a / "include").rglob("*.h")}
    static_headers = {p.relative_to(a_static / "include"): p.read_bytes() for p in (a_static / "include").rglob("*.h")}
    shared_headers.pop(Path("natpy_sharedliba.h"), None)
    if shared_headers != static_headers:
        failures.append("library A's include/ differs between its static and shared builds")
    for include in (a / "include", tree_stdlib_bundle(args.natpy, flavor) / "include"):
        for where in unexported_members(include):
            failures.append(f"a member defined in a library's .cpp is declared without its export macro: {where}")

    # When one run covers both backends, their programs share one directory (gc runs first).
    bin_dir = workdir / "bin"
    bin_dir.mkdir(exist_ok=True)
    exe = bin_dir / (f"app{suffix}.exe" if sys.platform == "win32" else f"app{suffix}")
    before = set(bin_dir.iterdir())
    build = [args.natpy, *toolchain_flag(args), *backend, "--linkage", "shared", "--lib", str(a), "--lib", str(b),
             "-I", str(PROGRAM), "--main", "main", "--runtime-file", str(app_data), "-o", str(exe),
             "--out-dir", str(work / "app-out"), str(PROGRAM / "main.py")]
    proc = run_cmd(build, TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        return failures + ["building the program failed"]
    run = run_binary(exe)
    if run.returncode != 0 or run.stdout.replace("\r\n", "\n") != expected_output(backend_name):
        failures.append(f"the program printed {run.stdout!r} (exit {run.returncode}, stderr {run.stderr[-2000:]!r}); "
                        f"expected {expected_output(backend_name)!r}")
    deployed = sorted(p.name for p in set(bin_dir.iterdir()) - before if p != exe and p.stem != exe.stem)
    for name in ("sharedliba", "sharedlibb", "natpy_stdlib"):
        if not any(file.startswith((name + suffix + ".", "lib" + name + suffix + ".")) for file in deployed):
            failures.append(f"no {name}{suffix} library deployed next to the program: {deployed}")
    if b_data.name not in deployed or app_data.name not in deployed:
        failures.append(f"B's and the program's run-time files are not deployed next to the program: {deployed}")
    if sys.platform == "win32":
        stdlib_dll = next((bin_dir / f for f in deployed if f.lower() in (f"natpy_stdlib{suffix}.dll",
                                                                         f"libnatpy_stdlib{suffix}.dll")), None)
        if stdlib_dll is None:
            failures.append(f"no stdlib DLL deployed next to the program: {deployed}")
        else:
            exports = pe_export_count(stdlib_dll)
            print(f"{TAG}: {stdlib_dll.name} exports {exports} of at most {PE_EXPORT_LIMIT}")
            if not 0 < exports <= PE_EXPORT_LIMIT:
                failures.append(f"{stdlib_dll.name} exports {exports} entries; a PE export table holds at most "
                                f"{PE_EXPORT_LIMIT}")

    # The program needs nothing but its own directory: it runs from elsewhere with every bundle moved away.
    parked = work / "parked"
    parked.mkdir()
    for bundle in (a, b):
        shutil.move(str(bundle), str(parked / bundle.name))
    moved = subprocess.run([str(exe)], capture_output=True, text=True, cwd=str(REPO_ROOT.anchor or "/"))
    for bundle in (a, b):
        shutil.move(str(parked / bundle.name), str(bundle))
    if moved.returncode != 0 or moved.stdout.replace("\r\n", "\n") != expected_output(backend_name):
        failures.append(f"run from another directory without the bundles: exit {moved.returncode}, "
                        f"{moved.stdout!r} {moved.stderr[-2000:]!r}")

    rebuild = run_cmd(build + ["-v"], TAG)
    log = rebuild.stdout + rebuild.stderr
    if rebuild.returncode != 0 or "S7: link: up to date" not in log or "S7: deployed" in log:
        failures.append("a rebuild with nothing changed relinked or redeployed")
    undeployed = work / "undeployed"
    undeployed.mkdir()
    proc = run_cmd([*build[:build.index("-o")], "--no-deploy", "-o", str(undeployed / exe.name), "--out-dir",
                    str(work / "undeployed-out"), str(PROGRAM / "main.py")], TAG)
    if proc.returncode != 0 or sorted(p.name for p in undeployed.iterdir() if p.stem != exe.stem):
        failures.append(f"--no-deploy placed {sorted(p.name for p in undeployed.iterdir())} (exit {proc.returncode})")

    # What --clean removes is what a build recorded: the libraries it placed, never those another build placed first.
    def recorded(out_dir: Path) -> set[str]:
        state = json.loads((out_dir / "natpy-state" / "state.json").read_text(encoding="utf-8"))
        return {Path(f).name for f in state.get("files", [])}

    second = bin_dir / ("second" + suffix + exe.suffix)
    proc = run_cmd([*build[:build.index("-o")], "-o", str(second), "--out-dir", str(work / "second-out"),
                    str(PROGRAM / "main.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        failures.append("building a second program into the same directory failed")
    elif not set(deployed) <= recorded(work / "app-out") or set(deployed) & recorded(work / "second-out"):
        failures.append(f"the first program's state should record {deployed} and the second's none of them: "
                        f"{sorted(recorded(work / 'app-out'))}, {sorted(recorded(work / 'second-out'))}")

    # Only B imported: A comes with it, through B's dependencies; a searched bundle nothing imports stays out.
    search = work / "search"
    search.mkdir()
    shutil.copytree(a, search / a.name)
    stray = build_library(args, work, STRAY, STRAY / "hostlib" / "core.py", "hostlib", "1.0.0", backend, [])
    if stray is None:
        return failures + ["the unrelated bundle"]
    shutil.copytree(stray, search / stray.name)
    only_b = work / "only_b"
    only_b.mkdir()
    exe_b = only_b / ("app_b.exe" if sys.platform == "win32" else "app_b")
    proc = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--linkage", "shared", "--lib", str(b),
                    "--lib-search", str(search), "-I", str(PROGRAM_B), "--main", "main", "-o", str(exe_b),
                    "--out-dir", str(work / "only_b-out"), str(PROGRAM_B / "main.py")], TAG)
    if proc.returncode != 0:
        print(proc.stdout + proc.stderr)
        failures.append("building the program importing B alone failed")
    else:
        ran = run_binary(exe_b)
        placed = sorted(p.name for p in only_b.iterdir())
        if ran.returncode != 0 or ran.stdout.replace("\r\n", "\n") != "derived 0\n":
            failures.append(f"the program importing B alone printed {ran.stdout!r} (exit {ran.returncode}, stderr "
                            f"{ran.stderr[-2000:]!r})")
        if not any("sharedliba" in name for name in placed) or any("hostlib" in name for name in placed):
            failures.append(f"importing B alone should deploy A and not the unrelated bundle: {placed}")

    # B was linked against A 1.0.0; another version of A is refused before anything links.
    a_newer = build_library(args, work, LIB_A, LIB_A / "sharedliba" / "core.py", "sharedliba", "1.0.1", backend, [])
    if a_newer is None:
        return failures + ["library A 1.0.1"]
    mismatched = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--linkage", "shared", "--lib", str(a_newer),
                          "--lib", str(b), "-I", str(PROGRAM), "--main", "main", "-o", str(work / "mismatched"),
                          "--out-dir", str(work / "mismatched-out"), str(PROGRAM / "main.py")], TAG)
    if mismatched.returncode == 0 or "was linked against 'sharedliba' 1.0.0" not in mismatched.stdout + mismatched.stderr:
        failures.append("B with another version of A was not refused for its exact dependency version")
    # Nor with A 1.0.0 rebuilt with other headers: the version alone does not pin it.
    rebuilt = work / "rebuilt" / a.name
    shutil.copytree(a, rebuilt)
    manifest = json.loads((rebuilt / "natpylib-manifest.json").read_text(encoding="utf-8"))
    manifest["headers_fingerprint"] = "0" * 32
    (rebuilt / "natpylib-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    other = run_cmd([args.natpy, *toolchain_flag(args), *backend, "--linkage", "shared", "--lib", str(rebuilt),
                     "--lib", str(b), "-I", str(PROGRAM), "--main", "main", "-o", str(work / "rebuilt-app"),
                     "--out-dir", str(work / "rebuilt-out"), str(PROGRAM / "main.py")], TAG)
    if other.returncode == 0 or "a rebuild with other headers" not in other.stdout + other.stderr:
        failures.append("B with A rebuilt with other headers was not refused")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "library_bundle_shared")
    args = parser.parse_args()
    # Each backend is a part of its own (--part).
    backends = ("gc", "no_gc")
    part = selected_part(args, len(backends))
    if part is not None:
        backends = (backends[part],)
    requested = Path(args.workdir).resolve()
    workdir = reset_workdir(short_work_directory(requested, WORK_DIRECTORY_DEPTH))
    failures = []
    try:
        for backend in backends:
            failures += [f"[{backend}] {failure}" for failure in check_backend(args, workdir, backend)]
    finally:
        discard_short_work_directory(requested, workdir)
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: shared libraries A and B (built against A) and the shared stdlib link into a program on "
          f"{' and '.join(backends)}; exceptions, classes, generics, module variables, threads and finalizers cross them; the "
          "libraries deploy beside it, rebuild incrementally and pin their dependency versions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
