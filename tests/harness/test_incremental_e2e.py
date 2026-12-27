#!/usr/bin/env python3
"""Incremental builds (docs/04-compiler-internals/pipeline.md §7, cli.md `--clean`/`--no-incremental`).

A build records in `<out-dir>/natpy-state/` what it produced, keyed by the content of its inputs. The next build of the
same out-dir:
- reuses the front end of every module whose source and reachable interfaces are unchanged (early cutoff: a body-only
  edit leaves its importers alone);
- reuses every object, link and library bundle whose inputs are unchanged.
Every decision is by content, never by file time (AGENTS.md rule 11), so this script also rewrites timestamps without
changing bytes (nothing may rebuild) and edits a file while setting its timestamp back (the edit must still rebuild).

After every incremental build the same sources are emitted cold, with `-c --no-incremental` in a fresh out-dir, and
the emitted headers and sources must be byte-identical: a reused module's saved interface has to carry everything its
importers' code generation reads.

It reads the counters `-v` prints:
- `S4-S5.5: reused <m>/<n> modules`;
- `S7: <reused>/<total> objects up to date`;
- `S7: link: up to date`, `S7: bundle up to date`.

Usage:
    python3 tests/harness/test_incremental_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, run_binary, run_cmd, toolchain_flag

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "incremental-e2e"
TAG = "test_incremental_e2e"

LIB_A = '''from typing import Final

LIMIT: Final = 7


def twice(x: int) -> int:
    return x * 2


def scale(x: int, factor: int = LIMIT) -> int:
    return x * factor


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value
'''

LIB_B = '''from a import Box, scale, twice


def quad(x: int) -> int:
    return twice(twice(x)) + scale(1) + Box[int](x).get()
'''

MAIN = '''from b import quad


def __main__() -> int:
    print(quad(3))
    return 0
'''

# main -> mid -> leaf, where mid only holds references to leaf's class: its header forward-declares it
# (header_deps.h), so a private edit of leaf recompiles leaf and mid but not main.
FWD_LEAF = '''class Leaf:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def get(self) -> int:
        return self.n
'''

FWD_MID = '''from leaf import Leaf


class Holder:
    leaf: Leaf

    def __init__(self, leaf: Leaf) -> None:
        self.leaf = leaf

    def value(self) -> int:
        return self.leaf.get()


def make(n: int) -> Holder:
    return Holder(Leaf(n))
'''

FWD_MAIN = '''from mid import make


def __main__() -> int:
    h = make(4)
    print(h.value() + 4)
    return 0
'''

# main hands its own parameters to functions of a module that an edit of main leaves alone: whether they borrow or keep
# them is read from that module's recorded interface.
LEND_LIB = '''class Leaf:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


kept: list[Leaf] = []


def peek(leaf: Leaf) -> int:
    return leaf.n


def keep(leaf: Leaf) -> None:
    kept.append(leaf)
'''

LEND_MAIN = '''from lib import Leaf, keep, kept, peek


def relay(leaf: Leaf) -> int:
    return peek(leaf)


def twice(leaf: Leaf) -> int:
    return relay(leaf) * 2


def store(leaf: Leaf) -> None:
    keep(leaf)


def __main__() -> int:
    leaf = Leaf(4)
    store(leaf)
    print(twice(leaf), kept[0].n)
    return 0
'''

KIND_BASE = '''class Base:
    @staticmethod
    def kind() -> str:
        return "base"

    def show(self) -> str:
        return self.kind()
'''

KIND_MAIN = '''from base import Base


class Sub(Base):
    pass


def __main__() -> int:
    b: Base = Sub()
    print(b.show(), b.kind())
    return 0
'''

KIND_REDEFINED = KIND_MAIN.replace("    pass\n", '''    @staticmethod
    def kind() -> str:
        return "sub"
''')

OBJECTS_RE = re.compile(r"S7: (\d+)/(\d+) objects up to date")
CACHED_RE = re.compile(r"(\d+)/(\d+) objects from the compile cache")
MODULES_RE = re.compile(r"S4-S5\.5: reused (\d+)/(\d+) modules")


class Failure(Exception):
    pass


class Project:
    def __init__(self, args, workdir: Path) -> None:
        self.args = args
        self.workdir = workdir
        self.src = workdir / "src"
        self.out = workdir / "out"
        self.binary = workdir / "app"
        self.cold_builds = 0
        self.src.mkdir()
        self.write("a.py", LIB_A)
        self.write("b.py", LIB_B)
        self.write("main.py", MAIN)

    def write(self, name: str, text: str) -> None:
        (self.src / name).write_text(text, encoding="utf-8")

    def natpy(self, *extra: str, out: Path, binary: Path | None) -> str:
        output = ["-o", str(binary)] if binary is not None else []
        result = run_cmd([
            self.args.natpy, *toolchain_flag(self.args), "-v", *extra,
            *output, "--out-dir", str(out), "--main", "main", str(self.src),
        ], TAG)
        log = result.stdout + result.stderr
        if result.returncode != 0:
            print(log)
            raise Failure(f"the build {' '.join(extra)} exited {result.returncode}")
        return log

    def build(self, *extra: str, out: Path | None = None, compare: bool = True) -> str:
        out = out or self.out
        log = self.natpy(*extra, out=out, binary=self.binary)
        if compare:
            self.compare_with_cold(out, extra)
        return log

    def compare_with_cold(self, out: Path, extra: tuple[str, ...]) -> None:
        """The emitted C++ of the incremental build must be the cold build's, byte for byte. The cold side only emits
        (`-c`): what incremental reuse can get wrong is a module's code, and emitting it is all the comparison reads.
        `-c` writes no PCH wrapper and no bootstrap, which every build writes afresh from its options and module list,
        so neither is compared."""
        self.cold_builds += 1
        cold = self.workdir / f"cold-{self.cold_builds}"
        flags = [flag for flag in extra if flag != "--clean"]
        self.natpy(*flags, "-c", "--no-incremental", out=cold, binary=None)
        def emitted(root: Path) -> dict[str, bytes]:
            return {
                str(path.relative_to(root)): path.read_bytes()
                for path in root.rglob("*")
                if path.suffix in (".h", ".cpp") and not path.name.startswith("natpy_pch_")
                and path.name != "__natpy_bootstrap.cpp"
            }
        warm_files, cold_files = emitted(out), emitted(cold)
        if warm_files.keys() != cold_files.keys():
            raise Failure(f"emitted files differ from a cold build: {sorted(warm_files.keys() ^ cold_files.keys())}")
        for name, content in warm_files.items():
            if content != cold_files[name]:
                raise Failure(f"{name} differs from the cold build's")

    def run(self, expected: str) -> None:
        result = run_binary(self.binary)
        if result.returncode != 0 or result.stdout.strip() != expected:
            raise Failure(f"the program printed {result.stdout!r} (exit {result.returncode}), expected {expected!r}")


def counter(pattern: re.Pattern, log: str, what: str) -> tuple[int, int] | None:
    match = pattern.search(log)
    return None if match is None else (int(match.group(1)), int(match.group(2)))


def expect(log: str, what: str, objects: int | str, linked: bool | None, modules: int | str | None = None) -> None:
    """`objects`/`modules`: how many are reused ("all", or a count); `modules=None` means no incremental front end ran
    (a cold build or a fallback to one); `linked=None` leaves the link to the inputs' content."""
    got = counter(OBJECTS_RE, log, what)
    if got is None:
        raise Failure(f"{what}: the build printed no 'objects up to date' counter")
    want = got[1] if objects == "all" else objects
    if got[0] != want:
        raise Failure(f"{what}: {got[0]}/{got[1]} objects up to date, expected {want}/{got[1]}")
    link_skipped = "S7: link: up to date" in log
    if linked is not None and link_skipped == linked:
        raise Failure(f"{what}: the link was {'skipped' if link_skipped else 'run'}, expected the opposite")
    reused = counter(MODULES_RE, log, what)
    if modules is None:
        if reused is not None:
            raise Failure(f"{what}: an incremental front end ran, expected a cold one")
        return
    if reused is None:
        raise Failure(f"{what}: no incremental front end ran")
    want_modules = reused[1] if modules == "all" else modules
    if reused[0] != want_modules:
        raise Failure(f"{what}: {reused[0]}/{reused[1]} modules reused, expected {want_modules}/{reused[1]}")


def check(project: Project, workdir: Path) -> None:
    # quad(3) = twice(twice(3)) + scale(1) + 3
    expect(project.build(), "cold build", 0, linked=True)
    project.run("22")

    expect(project.build(), "no-op rebuild", "all", linked=False, modules="all")
    project.run("22")

    # --color changes no artifact, so a styled run keeps the recorded state (its log read without the escapes).
    styled = project.build("--color", "on")
    if "\x1b[" not in styled:
        raise Failure("--color on printed no escape sequence")
    expect(re.sub("\x1b\\[[0-9;]*m", "", styled), "--color on rebuild", "all", linked=False, modules="all")

    # A body edit: only the edited module's front end and object are redone; its importers are cut off.
    project.write("a.py", LIB_A.replace("x * 2", "x + x + 1"))
    log = project.build()
    total = counter(OBJECTS_RE, log, "")[1]
    expect(log, "body edit of a", total - 1, linked=True, modules=2)
    project.run("25")

    # New timestamps on every file, bytes unchanged: nothing is redone.
    for path in [*project.src.rglob("*"), *project.out.rglob("*")]:
        if path.is_file():
            os.utime(path)
    expect(project.build(), "timestamps rewritten", "all", linked=False, modules="all")

    # An edit whose timestamp is set back before the last build is still an edit.
    a = project.src / "a.py"
    before = a.stat()
    project.write("a.py", LIB_A.replace("x * 2", "x * 3"))
    os.utime(a, ns=(before.st_atime_ns, before.st_mtime_ns - 10_000_000_000))
    expect(project.build(), "edit with an older timestamp", total - 1, linked=True, modules=2)
    project.run("37")

    # An interface edit (a Final constant an importer's omitted argument renders) redoes every module reaching it.
    project.write("a.py", LIB_A.replace("x * 2", "x * 3").replace("LIMIT: Final = 7", "LIMIT: Final = 8"))
    log = project.build()
    expect(log, "interface edit of a", counter(OBJECTS_RE, log, "")[0], linked=True, modules=0)
    project.run("38")

    # Taking a function's address changes its parameter ownership everywhere: the front end runs cold.
    project.write("b.py", LIB_B + "\n\ndef pick() -> int:\n    f = twice\n    return f(1)\n")
    log = project.build()
    if "the address-taken set changed" not in log:
        raise Failure("taking a function's address did not run the front end cold")
    expect(log, "address taken", counter(OBJECTS_RE, log, "")[0], linked=None)
    project.run("38")
    expect(project.build(), "address taken, rebuilt", "all", linked=False, modules="all")

    # A body edit that flips a noexcept fact (noexcept-inference.md §3) changes the interface: its importer is
    # redone, and the result is still the cold build's.
    twice_marked = re.compile(r"\btwice\(int64_t x\) noexcept;")
    if not twice_marked.search((project.out / "a" / "__init__.h").read_text(encoding="utf-8")):
        raise Failure("twice should be emitted noexcept while it cannot raise")
    current_a = LIB_A.replace("x * 2", "x * 3").replace("LIMIT: Final = 7", "LIMIT: Final = 8")
    project.write("a.py", current_a.replace("def twice(x: int) -> int:\n",
                                            "def twice(x: int) -> int:\n    if x > 1000:\n"
                                            "        raise ValueError(\"big\")\n"))
    log = project.build()
    reused = counter(MODULES_RE, log, "noexcept flip")
    if reused is None or reused[0] > 1:
        raise Failure(f"a body edit flipping twice's noexcept fact must redo b too; reused {reused}")
    if twice_marked.search((project.out / "a" / "__init__.h").read_text(encoding="utf-8")):
        raise Failure("twice must lose noexcept once it may raise")
    project.run("38")

    # A changed option is another configuration: nothing recorded applies.
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "changed option", 0, linked=True)
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "changed option, rebuilt", "all", linked=False, modules="all")

    # A deleted object and a modified object are each rebuilt, and nothing else. The rebuilt object has the bytes it
    # had, so whether the link runs again is the linker inputs' content to decide.
    built = sorted(project.out.rglob("*.o")) or sorted(project.out.rglob("*.obj"))
    built[0].unlink()
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "deleted object", total - 1, linked=None, modules="all")
    with built[-1].open("ab") as f:
        f.write(b"\0")
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "modified object", total - 1, linked=None, modules="all")

    # A modified emitted source redoes that module's front end, which writes the source back: its object, compiled
    # from those bytes, is still up to date.
    emitted = project.out / "b" / "__init__.cpp"
    emitted.write_text(emitted.read_text(encoding="utf-8") + "\n// edited\n", encoding="utf-8")
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "modified emitted source", "all", linked=False, modules=2)
    project.run("38")

    # A state file that cannot be read is no state: a full build that succeeds.
    (project.out / "natpy-state" / "state.json").write_text("{ not json", encoding="utf-8")
    expect(project.build("-D", "INCREMENTAL_E2E=1"), "corrupt state", 0, linked=True)
    project.run("38")

    # --clean removes what the last build wrote, and only that, then builds from scratch.
    foreign = project.out / "user-notes.txt"
    foreign.write_text("mine", encoding="utf-8")
    expect(project.build("-D", "INCREMENTAL_E2E=1", "--clean"), "--clean", 0, linked=True)
    if not foreign.is_file():
        raise Failure("--clean removed a file natpy did not write")
    project.run("38")

    # --no-incremental builds everything and records nothing.
    fresh = workdir / "out-no-incremental"
    log = project.build("--no-incremental", out=fresh, compare=False)
    if OBJECTS_RE.search(log) is not None or MODULES_RE.search(log) is not None or (fresh / "natpy-state").exists():
        raise Failure("--no-incremental reused or recorded build state")
    project.run("38")

    # --check reuses the front end too.
    result = run_cmd([project.args.natpy, *toolchain_flag(project.args), "-v", "-D", "INCREMENTAL_E2E=1", "--check",
                      "--out-dir", str(project.out), "--main", "main", str(project.src)], TAG)
    if result.returncode != 0 or counter(MODULES_RE, result.stdout + result.stderr, "") is None:
        print(result.stdout + result.stderr)
        raise Failure("--check did not reuse the recorded front end")

    # A library bundle is rewritten only when what it is written from changed.
    bundle_args = ["--emit", "library", "--lib-name", "incr", "--lib-version", "1.0.0"]
    lib_out = workdir / "out-lib"
    for attempt, want in ((0, False), (1, True)):
        result = run_cmd([
            project.args.natpy, *toolchain_flag(project.args), "-v", *bundle_args,
            "-o", str(workdir / "bundles"), "--out-dir", str(lib_out), str(project.src / "a.py"),
        ], TAG)
        log = result.stdout + result.stderr
        if result.returncode != 0:
            print(log)
            raise Failure(f"--emit library build {attempt + 1} exited {result.returncode}")
        if ("S7: bundle up to date" in log) != want:
            raise Failure(f"--emit library build {attempt + 1}: bundle reuse was {not want}, expected {want}")


class ForwardProject(Project):
    def __init__(self, args, workdir: Path) -> None:
        self.args = args
        self.workdir = workdir
        self.src = workdir / "src"
        self.out = workdir / "out"
        self.binary = workdir / "app"
        self.cold_builds = 0
        self.src.mkdir()
        self.write("leaf.py", FWD_LEAF)
        self.write("mid.py", FWD_MID)
        self.write("main.py", FWD_MAIN)


def check_forward_declared(args, workdir: Path) -> None:
    """A private field edit in a leaf leaves the importer of its importer up to date (forward-declared imports)."""
    (workdir / "forward").mkdir()
    project = ForwardProject(args, workdir / "forward")
    expect(project.build(), "forward: cold build", 0, linked=True)
    project.run("8")
    mid_header = (project.out / "mid" / "__init__.h").read_text(encoding="utf-8")
    if "class Leaf;" not in mid_header or "leaf/__init__.h" in mid_header:
        raise Failure("mid's header must forward-declare Leaf instead of including leaf's header")
    log = project.build()
    expect(log, "forward: no-op rebuild", "all", linked=False, modules="all")
    total = counter(OBJECTS_RE, log, "")[1]

    # A new private field in Leaf: leaf's own object and mid's (which includes leaf.h) are redone; main's is not.
    project.write("leaf.py", FWD_LEAF.replace("    n: int\n", "    n: int\n    _spare: int\n").replace(
        "        self.n = n\n", "        self.n = n\n        self._spare = 0\n"))
    log = project.build()
    expect(log, "forward: private field edit of leaf", total - 2, linked=True,
           modules=(counter(MODULES_RE, log, "") or (0,))[0])
    project.run("8")


class KindProject(Project):
    def __init__(self, args, workdir: Path) -> None:
        self.args = args
        self.workdir = workdir
        self.src = workdir / "src"
        self.out = workdir / "out"
        self.binary = workdir / "app"
        self.cold_builds = 0
        self.src.mkdir()
        self.write("base.py", KIND_BASE)
        self.write("main.py", KIND_MAIN)


def check_redefined_below(args, workdir: Path) -> None:
    """A subclass that starts or stops redefining a static method changes the code of the base's own module."""
    (workdir / "redefined").mkdir()
    project = KindProject(args, workdir / "redefined")
    project.build()
    project.run("base base")
    for text, expected in [(KIND_REDEFINED, "sub sub"), (KIND_MAIN, "base base")]:
        project.write("main.py", text)
        project.build()
        project.run(expected)


class LendProject(Project):
    def __init__(self, args, workdir: Path) -> None:
        self.args = args
        self.workdir = workdir
        self.src = workdir / "src"
        self.out = workdir / "out"
        self.binary = workdir / "app"
        self.cold_builds = 0
        self.src.mkdir()
        self.write("lib.py", LEND_LIB)
        self.write("main.py", LEND_MAIN)


def check_parameters_lent(args, workdir: Path) -> None:
    """A parameter passed on to a function of a reused module borrows exactly when a cold build says so."""
    (workdir / "lent").mkdir()
    project = LendProject(args, workdir / "lent")
    project.build()
    project.run("8 4")
    project.write("main.py", LEND_MAIN.replace("* 2", "* 3"))
    expect(project.build(), "lent: body edit of main", 2, linked=True, modules=1)
    project.run("12 4")
    header = (project.out / "main" / "__init__.h").read_text(encoding="utf-8")
    if not re.search(r"relay\(\S*Leaf\* leaf\)", header) or not re.search(r"store\(\S*Ref<\S*Leaf> leaf\)", header):
        raise Failure("relay must borrow its parameter and store must own it")


def check_compile_cache(args, workdir: Path) -> None:
    """Builds that share a compile cache (pipeline.md §7b), one after the other in every state that concurrent builds
    leave it in for each other: which of them the battery's own builds meet depends on their timing."""
    (workdir / "cache").mkdir()
    project = Project(args, workdir / "cache")
    cache = workdir / "cache" / "store"

    def build(what: str, cached: str) -> None:
        out = workdir / "cache" / f"out-{what}"
        log = project.natpy("--compile-cache", str(cache), out=out, binary=project.binary)
        project.run("22")
        got = counter(CACHED_RE, log, what)
        hits, total = got if got is not None else (0, 0)
        right = {"none": hits == 0, "some": 0 < hits < total, "all": got is not None and hits == total}[cached]
        if not right:
            raise Failure(f"cache, {what}: {hits}/{total} objects from the compile cache, expected {cached}")

    build("empty", "none")
    build("same", "all")
    project.write("a.py", LIB_A + "\n\ndef unused() -> int:\n    return 1\n")
    build("changed-header", "some")
    project.write("a.py", LIB_A)
    build("changed-back", "all")
    # Another build wrote the shared PCH's wrapper and has not published the PCH yet (Clang only).
    for pch in cache.glob("v*/pch/*/*.pch"):
        pch.unlink()
    build("pch-under-way", "all")
    for stored in cache.glob("v*/obj/*/*"):
        stored.write_bytes(b"damaged")
    build("damaged-objects", "none")


def check_rewritten_runtime(args, workdir: Path) -> None:
    """A checkout rewrites the runtime's headers without changing a byte: the PCH built from them is used again, and the
    units compiled with it do not take the rewritten headers for others (`#pragma once` goes by mtime in Clang)."""
    root = workdir / "rewritten"
    prefix = root / "prefix"
    natpy = Path(args.natpy).resolve()
    (prefix / "bin").mkdir(parents=True)
    shutil.copy2(natpy, prefix / "bin" / natpy.name)
    shutil.copytree(REPO_ROOT / "runtime" / "include" / "natpy_rt", prefix / "include" / "natpy_rt")
    shutil.copytree(REPO_ROOT / "third_party" / "sgcl" / "sgcl", prefix / "include" / "sgcl")
    shutil.copy2(REPO_ROOT / "third_party" / "miniz" / "miniz.h", prefix / "include" / "miniz.h")
    project = Project(argparse.Namespace(**{**vars(args), "natpy": str(prefix / "bin" / natpy.name)}), root)
    stdlib = ("--lib-search", str(natpy.parent.parent / "stdlib" / "bundles"))
    before = os.environ.get("NATPY_CACHE_DIR")
    os.environ["NATPY_CACHE_DIR"] = str(root / "cache")  # natpy compiles against its own copy of the headers, made there
    try:
        project.build(*stdlib, compare=False)
        headers = [path for path in (root / "cache").rglob("*") if path.is_file() and "include" in path.parts]
        if not headers:
            raise Failure("natpy made no copy of its runtime headers")
        for path in headers:
            os.utime(path, (2_000_000_000, 2_000_000_000))
        project.write("a.py", LIB_A.replace("x * 2", "x * 3"))
        log = project.build(*stdlib, compare=False)
        if "pch up-to-date" not in log:
            raise Failure("rewritten runtime headers: the PCH was built again")
        project.run("37")
    finally:
        if before is None:
            del os.environ["NATPY_CACHE_DIR"]
        else:
            os.environ["NATPY_CACHE_DIR"] = before


# Answers for a ccache of the version in its first line, records each compile, and runs it.
CCACHE = """#!/bin/sh
version='@VERSION@'
if [ "$1" = --version ]; then echo "$version"; exit 0; fi
echo "$1" >> "$0.log"
while case "$1" in *=*) true ;; *) false ;; esac; do shift; done
exec "$@"
"""


def check_ccache(args, workdir: Path) -> None:
    """Without a compile cache natpy runs its compiles through the ccache on PATH, if it is 4.8 or newer. The one of
    this machine, or its absence, must not decide which of that the battery tries, so each case has its own."""
    if os.name == "nt":
        return
    root = workdir / "ccache"
    root.mkdir()
    project = Project(args, root)
    path = os.environ["PATH"]
    kept = [d for d in path.split(os.pathsep) if d and not (Path(d) / "ccache").exists()]
    if shutil.which(args.cxx or "clang++", path=os.pathsep.join(kept)) is None:
        kept = path.split(os.pathsep)      # the compiler's own directory has a ccache: only the fakes are tried
    cases = [("ccache version 4.9.1", True), ("ccache version 5.0", True), ("ccache version 4.8", True),
             ("ccache version 4.7.4", False), ("ccache version 3.7", False), ("something else", False)]
    try:
        for number, (version, used) in enumerate(cases):
            tool = root / f"bin{number}" / "ccache"
            tool.parent.mkdir()
            tool.write_text(CCACHE.replace("@VERSION@", version), encoding="utf-8")
            tool.chmod(0o755)
            os.environ["PATH"] = os.pathsep.join([str(tool.parent), *kept])
            project.natpy(out=root / f"out{number}", binary=project.binary)
            project.run("22")
            log = tool.with_name("ccache.log")
            if log.exists() != used or (used and "compiler_check=content" not in log.read_text(encoding="utf-8")):
                raise Failure(f"ccache: `{version}` was {'not ' if used else ''}used")
        os.environ["PATH"] = os.pathsep.join(kept)
        project.natpy(out=root / "out-none", binary=project.binary)
        project.run("22")
    finally:
        os.environ["PATH"] = path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    workdir = reset_workdir(Path(args.workdir))
    try:
        check(Project(args, workdir), workdir)
        check_forward_declared(args, workdir)
        check_redefined_below(args, workdir)
        check_parameters_lent(args, workdir)
        check_compile_cache(args, workdir)
        check_rewritten_runtime(args, workdir)
        check_ccache(args, workdir)
    except Failure as failure:
        print(f"FAIL: {failure}")
        return 1
    print("PASS: incremental builds reuse unchanged modules, objects, links and bundles by content only, and emit "
          "what a cold build emits")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
