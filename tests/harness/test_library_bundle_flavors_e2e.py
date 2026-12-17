#!/usr/bin/env python3
"""Library-bundle flavors (docs/04-compiler-internals/library-bundles.md §4a).

A flavor is derived from the build flags (`<opt>[-lto][-<sanitizer>...]`), names the bundle directory
(`<name>-<version>+<flavor>.natpylib`) and records the properties a consumer must honor (`compat`). This script
checks, with `tests/multi/library_bundle_producer` / `library_bundle_consumer`:

  * producer naming and manifest for plain, `-O3 -flto` and `-fsanitize=address` builds;
  * the compat rules at the consumer (an LTO bundle needs `-flto`; sanitizer sets must be equal; a non-LTO
    bundle links into an LTO build);
  * `--bundle-merge` merges platforms/backends of one flavor and refuses different flavors;
  * flag validation (`-fsanitize` through `--cxxflags`, a missing `--lib-name`);
  * an ASan bundle consumed by an ASan build runs.

The plain stdlib these builds link is the tree's own `o0` bundle when the harness names it (`--stdlib-bundle`), and
otherwise one built here; the ASan stdlib is always built here, at `-O0`: compat holds only LTO and the sanitizer set,
so an `-O2 -g` ASan consumer links it, and it costs a fraction of an optimized build.

Usage:
    python3 tests/harness/test_library_bundle_flavors_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

from bundle_e2e_common import (REPO_ROOT, add_common_args, bundle_path, lib_args, reset_workdir, run_binary,
                               run_cmd, toolchain_flag, tree_stdlib_flavor)

STDLIB_SRC = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"
PRODUCER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_producer"
CONSUMER_SRC = REPO_ROOT / "tests" / "multi" / "library_bundle_consumer"
DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "library-bundle-flavors-e2e"
TAG = "test_library_bundle_flavors_e2e"


def fail(message: str, *outputs) -> int:
    for out in outputs:
        if out:
            print(out)
    print(f"FAIL: {message}")
    return 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    parser.add_argument("--stdlib-bundle", default="",
                        help="an `o0` stdlib bundle holding both backends (SCons builds one for every natpy it tests), "
                             "linked by the plain builds instead of building it here")
    args = parser.parse_args(argv)
    # A sibling directory with a short name: the bundles below nest deeply, and cl.exe/link.exe/lib.exe fail on
    # paths of 260+ characters (a CI workspace on a network share already uses ~185 before the test name).
    workdir = reset_workdir(Path(args.workdir).parent / "flv")
    consumer_root = workdir / "consumer-src"
    shutil.copytree(CONSUMER_SRC, consumer_root)
    tc = toolchain_flag(args, with_mode=False)

    # The stdlib is itself a bundle: each build below links one whose compat matches its own flags (plain, or ASan),
    # whatever flavors the tree ships.
    stdlibs: dict[str, Path] = {}

    asan_skip_reason = ""

    def build_stdlib(key: str, flags: list[str], *extra: str) -> Path | None:
        nonlocal asan_skip_reason
        built = run_cmd([
            args.natpy, *tc, "--emit", "library", "--no-stdlib", *flags, *extra, "--lib-name", "natpy_stdlib",
            "--lib-version", "0.1.0", "-I", str(STDLIB_SRC), "-o", str(workdir / f"s{key}"),
            "--out-dir", str(workdir / f"s{key}o"), str(STDLIB_SRC),
        ], TAG)
        if built.returncode != 0:
            text = built.stdout + built.stderr
            print(text)
            # MSVC's AddressSanitizer runtime is an optional Visual Studio component.
            if key == "as" and args.windows_toolchain == "msvc" and re.search(r"LNK1356|clang_rt\.asan", text):
                asan_skip_reason = "the Visual Studio AddressSanitizer component is not installed"
            return None
        return next((workdir / f"s{key}").glob("natpy_stdlib-0.1.0+*.natpylib"))

    asan = build_stdlib("as", ["-O0", "-fsanitize=address"])
    asan_supported = asan is not None
    if asan_skip_reason:
        print(f"SKIP: ASan cases ({asan_skip_reason})")
    if asan is None and not asan_skip_reason:
        return fail("ASan stdlib bundle build did not exit 0")
    if args.stdlib_bundle:
        stdlibs["plain"] = Path(args.stdlib_bundle)
    else:
        plain_gc = build_stdlib("pg", ["-O0"])
        plain_nogc = build_stdlib("pn", ["-O0"], "--no-gc")
        if plain_gc is None or plain_nogc is None:
            return fail("stdlib bundle build did not exit 0")
        merged_stdlib = run_cmd([args.natpy, "--bundle-merge", str(plain_gc), str(plain_nogc), "-o",
                                 str(workdir / "sp")], TAG)
        if merged_stdlib.returncode != 0:
            return fail("merging the plain stdlib backends failed", merged_stdlib.stdout, merged_stdlib.stderr)
        stdlibs["plain"] = next((workdir / "sp").glob("natpy_stdlib-0.1.0+*.natpylib"))
    if asan is not None:
        stdlibs["asan"] = asan

    def stdlib_args(flags) -> list[str]:
        key = "asan" if "-fsanitize=address" in flags else "plain"
        return ["--no-stdlib", "--lib", str(stdlibs[key])]

    def produce(tag: str, *flags: str):
        out_parent = workdir / tag
        return run_cmd([
            args.natpy, *tc, "--emit", "library", *flags, *stdlib_args(flags),
            "-I", str(PRODUCER_SRC), *lib_args(out_parent / "mypkg-1.0.0"),
            "--out-dir", str(workdir / f"{tag}-out"),
            str(PRODUCER_SRC / "mypkg" / "shapes.py"),
        ], TAG)

    def consume(bundle: Path, *flags: str, check_only: bool = True, binary: Path | None = None):
        # Explicit --lib bundles link as given, dependents first (library-bundles.md §5): GNU ld resolves archives
        # left to right, so mypkg precedes the stdlib it needs.
        cmd = [args.natpy, *tc, "--lib", str(bundle), *stdlib_args(flags), "-I", str(consumer_root),
               "--main", "main", *flags]
        if check_only:
            cmd.append("--check")
        else:
            cmd += ["-o", str(binary), "--out-dir", str(workdir / f"{binary.name}-out")]
        return run_cmd(cmd + [str(consumer_root / "main.py")], TAG)

    # --- producer naming + manifest ------------------------------------------------------------------------
    cases = {
        "plain": ([], "o0"),
        "lto": (["-O3", "-flto"], "o3-lto"),
    }
    if asan_supported:
        cases["asan"] = (["-O2", "-g", "-fsanitize=address"], "o2-asan")
    bundles: dict[str, Path] = {}
    for tag, (flags, flavor) in cases.items():
        built = produce(tag, *flags)
        if built.returncode != 0:
            return fail(f"producer build for flavor {flavor} did not exit 0", built.stdout, built.stderr)
        bundle = bundle_path(workdir / tag / "mypkg-1.0.0", flavor)
        manifest_path = bundle / "natpylib-manifest.json"
        if not manifest_path.is_file():
            return fail(f"expected bundle directory {bundle.name}")
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("flavor") != flavor or manifest.get("version") != "1.0.0":
            return fail(f"manifest flavor/version wrong for {flavor}: {manifest.get('flavor')!r}")
        if manifest["compat"]["lto"] != ("lto" in flavor):
            return fail(f"manifest compat.lto wrong for {flavor}")
        if manifest["compat"]["sanitizers"] != (["address"] if "asan" in flavor else []):
            return fail(f"manifest compat.sanitizers wrong for {flavor}")
        if manifest["traits"]["g"] != (tag == "asan"):
            return fail(f"manifest traits.g wrong for {flavor}")
        link = manifest["targets"][0]["link"]
        if not link or not all((bundle / "lib" / manifest["targets"][0]["platform"] / manifest["targets"][0]["backend"] / f).is_file() for f in link):
            return fail(f"manifest link list does not name archives in the slot for {flavor}: {link}")
        bundles[tag] = bundle

    # --- consumer compat rules -----------------------------------------------------------------------------
    ok = consume(bundles["plain"])
    if ok.returncode != 0:
        return fail("a plain bundle must be consumable by a plain build", ok.stdout, ok.stderr)
    lto_into_lto = consume(bundles["plain"], "-O3", "-flto")
    if lto_into_lto.returncode != 0:
        return fail("a non-LTO bundle must link into an LTO build", lto_into_lto.stdout, lto_into_lto.stderr)
    bad = consume(bundles["lto"])
    if bad.returncode == 0 or "compat.lto" not in bad.stdout + bad.stderr:
        return fail("an LTO bundle must be refused by a build without -flto (compat.lto)", bad.stdout, bad.stderr)
    ok = consume(bundles["lto"], "-O3", "-flto")
    if ok.returncode != 0:
        return fail("an LTO bundle must be consumable by an LTO build", ok.stdout, ok.stderr)
    if asan_supported:
        bad = consume(bundles["asan"])
        if bad.returncode == 0 or "compat.sanitizers" not in bad.stdout + bad.stderr:
            return fail("an ASan bundle must be refused by a build without it (compat.sanitizers)", bad.stdout, bad.stderr)
        bad = consume(bundles["plain"], "-fsanitize=address")
        if bad.returncode == 0 or "compat.sanitizers" not in bad.stdout + bad.stderr:
            return fail("a plain bundle must be refused by an ASan build (compat.sanitizers)", bad.stdout, bad.stderr)

        # --- ASan round trip -----------------------------------------------------------------------------------
        binary = workdir / "asan-bin"
        built = consume(bundles["asan"], "-O2", "-g", "-fsanitize=address", check_only=False, binary=binary)
        if built.returncode != 0:
            return fail("ASan consumer build did not exit 0", built.stdout, built.stderr)
        run = run_binary(binary)
        if run.returncode != 0 or run.stdout.strip() != "7":
            return fail(f"ASan consumer exited {run.returncode}, stdout {run.stdout!r}", run.stderr)


    if args.windows_toolchain == "msvc":
        rejected = run_cmd([args.natpy, *tc, "--check", "-fsanitize=undefined", str(consumer_root / "main.py")], TAG)
        if rejected.returncode == 0 or "MSVC supports only -fsanitize=address" not in rejected.stdout + rejected.stderr:
            return fail("-fsanitize=undefined must be rejected with --windows-toolchain msvc", rejected.stdout,
                        rejected.stderr)

    if args.windows_toolchain == "clang-cl":
        rejected = run_cmd([args.natpy, *tc, "--check", "-fsanitize=thread", str(consumer_root / "main.py")], TAG)
        if rejected.returncode == 0 or "clang-cl has no -fsanitize=thread" not in rejected.stdout + rejected.stderr:
            return fail("-fsanitize=thread must be rejected with --windows-toolchain clang-cl", rejected.stdout,
                        rejected.stderr)
        # The MSVC ABI: the /MD CRT and the STL of the Visual Studio clang's driver picked (library-bundles.md §4).
        compat = json.loads((bundles["plain"] / "natpylib-manifest.json").read_text())["compat"]
        if compat.get("crt") != "md" or not compat.get("msvc_stl") or compat.get("toolchain") != "clang":
            return fail(f"a clang-cl bundle's compat must name clang, the md CRT and the MSVC STL: {compat}")

    # --- merge: backends of one flavor merge, different flavors do not -------------------------------------
    nogc = produce("plain-nogc", "--no-gc")
    if nogc.returncode != 0:
        return fail("--no-gc producer build did not exit 0", nogc.stdout, nogc.stderr)
    merged = run_cmd([args.natpy, "--bundle-merge", str(bundles["plain"]),
                      str(bundle_path(workdir / "plain-nogc" / "mypkg-1.0.0")), "-o", str(workdir / "merged")], TAG)
    merged_dir = bundle_path(workdir / "merged" / "mypkg-1.0.0")
    if merged.returncode != 0 or not merged_dir.is_dir():
        return fail("merging two backends of one flavor failed", merged.stdout, merged.stderr)
    targets = json.loads((merged_dir / "natpylib-manifest.json").read_text())["targets"]
    if sorted(t["backend"] for t in targets) != ["gc", "no_gc"]:
        return fail(f"merged manifest targets wrong: {targets}")
    for backend_flag in ([], ["--no-gc"]):
        if consume(merged_dir, *backend_flag).returncode != 0:
            return fail(f"merged bundle not consumable with {backend_flag or 'gc'}")
    refused = run_cmd([args.natpy, "--bundle-merge", str(bundles["plain"]), str(bundles["lto"]),
                       "-o", str(workdir / "merged-bad")], TAG)
    if refused.returncode == 0 or "different flavors" not in refused.stdout + refused.stderr and \
            "flavor" not in refused.stdout + refused.stderr:
        return fail("merging different flavors must be refused", refused.stdout, refused.stderr)

    # --- flag validation -----------------------------------------------------------------------------------
    smuggled = run_cmd([args.natpy, *tc, "--check", "--cxxflags", "-fsanitize=address",
                        str(consumer_root / "main.py")], TAG)
    if smuggled.returncode == 0 or "-fsanitize" not in smuggled.stdout + smuggled.stderr:
        return fail("-fsanitize through --cxxflags must be rejected", smuggled.stdout, smuggled.stderr)
    nameless = run_cmd([args.natpy, *tc, "--emit", "library", "-I", str(PRODUCER_SRC), "-o", str(workdir / "x"),
                        str(PRODUCER_SRC / "mypkg" / "shapes.py")], TAG)
    if nameless.returncode == 0 or "--lib-name" not in nameless.stdout + nameless.stderr:
        return fail("--emit library without --lib-name must be rejected", nameless.stdout, nameless.stderr)

    # --- the implicit stdlib bundle: strict flavor selection, interface-only runs, --no-stdlib ---------------
    shipped = tree_stdlib_flavor(args.natpy)
    consumer_main = str(consumer_root / "main.py")
    missing = run_cmd([args.natpy, *tc, "-O2", "-o", str(workdir / "o2-bin"), "--out-dir", str(workdir / "o2-out"),
                       "--lib", str(bundles["plain"]), "-I", str(consumer_root), "--main", "main", consumer_main], TAG)
    text = missing.stdout + missing.stderr
    if missing.returncode == 0 or "stdlib flavor 'o2' not found" not in text or shipped not in text:
        return fail("a build whose flavor the tree does not ship must fail naming the available flavors", text)
    explicit = run_cmd([args.natpy, *tc, "--stdlib-flavor", "o2", "--check", "--lib", str(bundles["plain"]),
                        "-I", str(consumer_root), "--main", "main", consumer_main], TAG)
    if explicit.returncode == 0 or "stdlib flavor 'o2' not found" not in explicit.stdout + explicit.stderr:
        return fail("--stdlib-flavor naming a missing flavor must fail even for --check", explicit.stdout, explicit.stderr)
    interface_only = run_cmd([args.natpy, *tc, "-O2", "-c", "--out-dir", str(workdir / "c-out"),
                              "--lib", str(bundles["plain"]), "-I", str(consumer_root), "--main", "main",
                              consumer_main], TAG)
    if interface_only.returncode != 0:
        return fail("-c needs no archive, so any shipped stdlib flavor must serve it", interface_only.stdout,
                    interface_only.stderr)
    if (workdir / "c-out" / "builtins").exists():
        return fail("-c must emit only the project's own modules, never the stdlib")
    misuse = run_cmd([args.natpy, *tc, "--no-stdlib", "--stdlib-flavor", shipped, "--check", consumer_main], TAG)
    if misuse.returncode == 0 or "--stdlib-flavor" not in misuse.stdout + misuse.stderr:
        return fail("--stdlib-flavor with --no-stdlib must be a usage error", misuse.stdout, misuse.stderr)

    print("PASS: library bundle flavors (naming, manifest compat, consumer checks, merge, ASan round trip, "
          "implicit stdlib flavor selection)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
