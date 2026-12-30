#!/usr/bin/env python3
"""How natpy drives a toolchain this machine lacks, and what it reports when one fails (cli.md section 4).

The compilers are stand-ins (fake_toolchain.py) that write the files their command lines ask for: natpy goes through a
whole MSVC, GCC or iOS build, incremental and cached, and the script checks the commands it ran, the files it recorded and
its messages. Nothing here checks generated code; the CI legs of each platform do.

Skipped on Windows, where a stand-in cannot be an executable and the real toolchains run.

Usage:
    python3 tests/harness/test_driver_toolchains_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fake_toolchain
from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir, tree_stdlib_bundle, tree_stdlib_flavor

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "driver-toolchains-e2e"
TAG = "test_driver_toolchains_e2e"

MAIN = "from util import twice\n\n\ndef __main__() -> int:\n    return twice(1)\n"
UTIL = "def twice(x: int) -> int:\n    return x * 2\n"
# A module that imports nothing: a library of it builds against no stdlib.
PLAIN = "def inc(x: int) -> int:\n    return x + 1\n"


class Failure(Exception):
    pass


class Scene:
    """One scratch directory with a small program, and natpy run on it with a stand-in toolchain."""

    def __init__(self, args, name: str) -> None:
        self.natpy = str(Path(args.natpy).resolve())
        self.dir = Path(args.workdir).resolve() / name
        self.tools = self.dir / "tools"
        self.log = self.dir / "commands.log"
        self.src = self.dir / "src"
        self.src.mkdir(parents=True)
        (self.src / "main.py").write_text(MAIN, encoding="utf-8")
        (self.src / "util.py").write_text(UTIL, encoding="utf-8")
        self.output = ""
        self.path = str(fake_toolchain.install(self.dir / "path", "ccache").parent) + os.pathsep + os.environ["PATH"]

    def tool(self, name: str) -> str:
        return str(fake_toolchain.install(self.tools, name))

    def file(self, name: str, text: str = "x") -> str:
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def run(self, *argv: str, code: int = 0, expect: str | tuple[str, ...] = (), sources: list[str] | None = None,
            **env: str) -> list[list[str]]:
        """Runs natpy on the program; its exit code must be `code` and its output must hold `expect`. Returns the
        commands it ran."""
        self.log.unlink(missing_ok=True)
        sources = [str(self.src)] if sources is None else sources
        command = [self.natpy, "--color", "off", "-v", *argv, *sources]
        print(f"[{TAG}] running: " + " ".join(command))
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=self.dir,
                              env={**os.environ, "FAKE_TOOL_LOG": str(self.log), "PATH": self.path, **env})
        self.output = proc.stdout + proc.stderr
        if proc.returncode != code:
            raise Failure(f"exit code {proc.returncode}, expected {code}\n{self.tail()}")
        for text in (expect,) if isinstance(expect, str) else expect:
            if text not in self.output:
                raise Failure(f"the output lacks {text!r}\n{self.tail()}")
        return fake_toolchain.commands(self.log)

    def tail(self) -> str:
        return "\n".join(line[:400] for line in self.output.splitlines()[-25:])

    def lacks(self, text: str) -> None:
        if text in self.output:
            raise Failure(f"the output has {text!r}\n{self.tail()}")


def check(condition: object, what: str) -> None:
    if not condition:
        raise Failure(what)


def with_arg(commands: list[list[str]], text: str) -> list[list[str]]:
    return [c for c in commands if any(text in a for a in c)]


def edit_json(path: Path, change) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def shared_stdlib_file(args) -> str:
    """The file name of the shared library in the tree's shared stdlib bundle."""
    bundle = tree_stdlib_bundle(args.natpy, tree_stdlib_flavor(args.natpy) + "-shared")
    manifest = json.loads((bundle / "natpylib-manifest.json").read_text(encoding="utf-8"))
    return next(t["runtime"][0] for t in manifest["targets"] if t["backend"] == "gc")


def msvc_program(args) -> None:
    scene = Scene(args, "msvc-program")
    cl = scene.tool("cl")
    extra = scene.file("extra/glue.c", "int glue;")
    build = ["--cxx", cl, "--main", "main", "-o", "bin/app", "--extra-source", extra, "--runtime-file",
             scene.file("data.bin")]
    commands = scene.run(*build)
    pch = with_arg(commands, "/Yc")
    check(len(pch) == 1 and with_arg(pch, "/Fonatpy-out/natpy_pch_gc.h.obj"), f"one /Yc compile with its object: {pch}")
    users = with_arg(commands, "/Yu")
    check(len(users) == 3 and not with_arg(users, "glue.c"), f"both modules and the bootstrap use the PCH: {users}")
    check(with_arg(commands, "glue.c")[0].count("/TC") == 1, "the C source is compiled as C")
    link = with_arg(commands, "/Fe")
    check(len(link) == 1 and "natpy-out/natpy_pch_gc.h.obj" in link[0], f"the link has the PCH's object: {link}")
    check(not with_arg(link, "/Yu"), "the link takes no PCH flag")
    check((scene.dir / "bin" / "data.bin").is_file(), "the run-time file is deployed beside app.exe")
    # Everything is reused, `app.exe` found under the name link.exe gave it; then --clean removes it.
    check(not scene.run(*build, expect=("4/4 objects up to date", "S7: link: up to date", "pch up-to-date")),
          "an unchanged build runs nothing")
    scene.run(*build, "--rebuild-pch", expect="S7: generating precompiled header")
    scene.run(*build, "--clean")
    check(len(fake_toolchain.commands(scene.log)) == 6, "--clean builds everything again")
    # A failed PCH costs only the PCH.
    commands = scene.run(*build, "--rebuild-pch", expect="falling back to no PCH", FAKE_TOOL_FAIL="/Yc")
    check(not with_arg(commands, "/Yu"), "no compile uses a PCH that failed")
    commands = scene.run("--cxx", cl, "--main", "main", "--out-dir", "blocked-pch", expect="S7: precompiled header ready")
    (scene.dir / "blocked-cpp" / "natpy_pch_gc.h.cpp" / "x").mkdir(parents=True)
    scene.run("--cxx", cl, "--main", "main", "--out-dir", "blocked-cpp", expect="falling back to no PCH")
    (scene.dir / "blocked-h" / "natpy_pch_gc.h" / "x").mkdir(parents=True)
    scene.run("--cxx", cl, "--main", "main", "--out-dir", "blocked-h", expect="falling back to no PCH")
    commands = scene.run("--cxx", cl, "--main", "main", "-flto", "--stdlib-flavor", "o0", "--out-dir", "ltcg")
    check(with_arg(commands, "/Yc"), "an LTCG program keeps its PCH")
    # The compile cache works with cl.exe's dependency files too, without a shared PCH.
    cached = [*build, "--compile-cache", "cache"]
    scene.run(*cached, "--out-dir", "one")
    scene.run(*cached, "--out-dir", "one", "--no-incremental", expect="4/4 objects from the compile cache")
    # Debug information records paths, so such objects are not shared between directories.
    for flag in ("/Z7", "/Zi", "/ZI"):
        for out in ("a", "b"):
            scene.run("--cxx", cl, "--main", "main", "--no-pch", "--cxxflags", "/W4 " + flag, "--compile-cache",
                      "cache", "--out-dir", out + flag[1:], expect="0/3 objects from the compile cache")


def msvc_libraries(args) -> None:
    scene = Scene(args, "msvc-library")
    plain = [scene.file("lib/plain.py", PLAIN)]
    cl = scene.tool("cl")
    ar = scene.tool("ar")
    library = ["--cxx", cl, "--ar", ar, "--emit", "library", "--lib-name", "lib", "--lib-version", "1", "-o", "out"]
    commands = scene.run(*library, sources=plain)
    archive = with_arg(commands, "rcs")[0]
    check(archive[2].endswith("natpy_bundle_lib.lib") and "natpy-out/natpy_pch_gc.h.obj" in archive,
          f"the archive is named as MSVC's and holds the PCH's object: {archive}")
    # An LTCG library is built without the PCH: a consumer's /LTCG would open it again.
    commands = scene.run(*library, "-flto", sources=plain)
    check(not with_arg(commands, "/Yc") and not with_arg(commands, "/Yu") and with_arg(commands, "/GL"),
          f"no PCH in an LTCG library: {commands}")

    static = ["--cxx", cl, "--ar", ar, "--no-stdlib", "--emit", "static", "--lib-name", "own"]
    archive = with_arg(scene.run(*static, "--rebuild-pch", sources=plain), "own.lib")
    check(len(archive) == 1 and "natpy-out/natpy_pch_gc.h.obj" in archive[0],
          f"a static library is named as MSVC's and holds the PCH's object: {archive}")

    # Shared: a DLL with its import library and, from a debug build, its program database.
    shared = [*library, "--linkage", "shared", "--no-stdlib", "--no-gc"]
    for debug in ([], ["-g"]):
        commands = scene.run(*shared, *debug, "--runtime-file", scene.file("dep.dll"), sources=plain)
        check(with_arg(with_arg(commands, "/LD"), "/IMPLIB:natpy-out/natpy_shared/lib_no_gc.lib"), "the DLL is linked")
        bundle = next((scene.dir / "out").glob("lib-1+*-shared.natpylib"))
        slot = json.loads((bundle / "natpylib-manifest.json").read_text(encoding="utf-8"))["targets"][0]
        check(slot["link"] == ["lib_no_gc.lib"] and slot["runtime"] == ["lib_no_gc.dll", "dep.dll"], f"its slot: {slot}")
        check(slot.get("debug") == (["lib_no_gc.pdb"] if debug else None), f"its program database: {slot}")
        check("NATPY_SHARED_lib" in slot["defines"], f"its import define: {slot}")
    scene.run(*shared, "--runtime-file", scene.file("own/LIB_no_gc.dll"), sources=plain, code=3,
              expect="has the name of the library's own lib_no_gc.dll")


def gcc_program(args) -> None:
    scene = Scene(args, "gcc")
    build = ["--cxx", scene.tool("g++"), "--main", "main"]
    commands = scene.run(*build)
    check(len(with_arg(commands, "c++-header")) == 1, "one precompiled header")
    check(all("natpy_pch_gc.h" in c for c in commands if "-c" in c), "GCC finds the .gch beside the header it includes")
    check((scene.dir / "a.out").is_file(), "an output without a name is a.out")
    scene.run(*build, "--no-pch", "--out-dir", "no-pch", expect="--no-pch set")
    # Debug information records paths, so a debug build's cache entries serve only its own directories.
    for flags, shared in ((["-g"], 0), (["--cxxflags", "-g3"], 0), (["--cxxflags", "-g0"], 3)):
        name = "-".join(f.strip("-") for f in flags)
        cached = [*build, *flags, "--no-pch", "--compile-cache", name + "-cache"]
        scene.run(*cached, "--out-dir", name + "-one")
        scene.run(*cached, "--out-dir", name + "-two", expect=f"{shared}/3 objects from the compile cache")


def ccache(args) -> None:
    # A ccache on PATH that natpy can configure wraps every compile, and no link; any other is not used.
    scene = Scene(args, "ccache")
    build = ["--cxx", scene.tool("clang++"), "--main", "main"]
    commands = scene.run(*build, FAKE_CCACHE="ccache version 4.9.1")
    wrapped = [c for c in with_arg(commands, "compiler_check=content") if "-c" in c]
    check(len(wrapped) >= 3 and all(c[0] == "ccache" and "depend_mode=true" in c for c in wrapped), f"wrapped: {wrapped}")
    objects = [c for c in commands if c[0] != "ccache" and "-c" in c]
    check(objects and all(any(w[-len(c) + 1:] == c[1:] for w in wrapped) for c in objects),
          f"every compile goes through ccache: {objects}")
    for banner in ("ccache version 4.7.9", "ccache version unknown", "sccache 0.8"):
        check(not [c for c in scene.run(*build, "--clean", FAKE_CCACHE=banner) if c[0] == "ccache"], f"{banner!r} is not used")
    # The compile cache does the same work itself.
    commands = scene.run(*build, "--clean", "--compile-cache", "cache", FAKE_CCACHE="ccache version 4.9.1")
    check(not [c for c in commands if c[0] == "ccache"], "one cache at a time")


def unity(args) -> None:
    scene = Scene(args, "unity")
    for i in range(12):
        scene.file(f"src/m{i}.py", PLAIN)
    clang, ar = scene.tool("clang++"), scene.tool("ar")
    for size in ("2", "3"):
        commands = scene.run("--cxx", clang, "--main", "main", "--unity-build", size, "--out-dir", size)
        units = with_arg(with_arg(commands, "__natpy_unity__"), "-c")
        check(1 < len([c for c in units if "-c" in c]) < 14, f"14 modules in fewer units: {len(units)}")
    # A file group's flags are its own file's, a Visual Studio project lists every module, and one module is one unit.
    for extra, sources in ((["--file-group", "src/util.py", "--group-optimize", "3"], None),
                           ([], [scene.file("one/alone.py", MAIN.split("\n", 3)[3].replace("twice(1)", "1"))])):
        commands = scene.run("--cxx", clang, "--unity-build", "4", "--out-dir", "no-units",
                             *(["--main", "main"] if sources is None else []), *extra, sources=sources)
        check(not with_arg(commands, "__natpy_unity__"), "no unit file")
    scene.run("--windows-toolchain", "msvc", "--unity-build", "4", "--main", "main", "--emit-vcxproj", "vs")
    check("__natpy_unity__" not in (scene.dir / "vs" / "main.vcxproj").read_text(encoding="utf-8"), "no unit file")
    # A library archives the units' objects.
    commands = scene.run("--cxx", clang, "--ar", ar, "--unity-build", "4", "--emit", "library", "--lib-name", "u",
                         "--lib-version", "1", "-o", "out", "--out-dir", "lib")
    archive = with_arg(commands, "rcs")[0]
    check(with_arg([archive], "__natpy_unity__"), f"the archive holds the units' objects: {archive}")


def frameworks(args) -> None:
    scene = Scene(args, "ios")
    plain = [scene.file("lib/plain.py", PLAIN)]
    clang = scene.tool("clang++")
    ios = ["--cxx", clang, "--linkage", "shared", "--no-stdlib", "--no-gc", "--target", "ios-arm64", "--lib-name", "Kit",
           "--lib-version", "2.1"]
    library = [*ios, "--emit", "library", "-o", "out"]
    scene.run(*library, sources=plain, code=2, expect="needs the deployment target")
    library += ["--ccflags", "-mios-version-min=16.0"]
    commands = scene.run(*library, sources=plain)
    check(with_arg(commands, "-install_name,@rpath/Kit_no_gc.framework/Kit_no_gc"), "the install name is the framework's")
    slot = next((scene.dir / "out").glob("*.natpylib")) / "lib" / "ios-arm64" / "no_gc" / "Kit_no_gc.framework"
    check("<string>16.0</string>" in (slot / "Info.plist").read_text(encoding="utf-8"), "Info.plist names iOS 16")
    if sys.platform == "darwin":
        check((slot / "_CodeSignature").is_dir(), "the framework is signed")
        scene.file("unsigned/natpy_shared/Kit_no_gc.framework/_CodeSignature")
        scene.run(*library, "--out-dir", "unsigned", sources=plain, code=3, expect="codesign of ")
    check(not scene.run(*library, sources=plain, expect="S7: bundle up to date"), "nothing is rebuilt")
    # A bare framework, and Info.plist in the way.
    shared = [*ios, "--emit", "shared", "--ccflags", "-mios-version-min=16.0", "-o"]
    scene.run(*shared, "bare/Kit.framework", sources=plain)
    check((scene.dir / "bare" / "natpy_Kit.h").is_file(), "its C header sits beside it")
    (scene.dir / "taken" / "Kit.framework" / "Info.plist" / "x").mkdir(parents=True)
    scene.run(*shared, "taken/Kit.framework", sources=plain, code=3, expect="failed to write 'taken/Kit.framework/Info")
    # A program finds its frameworks in Frameworks/ beside it.
    alone = scene.file("app/alone.py", MAIN.split("\n", 3)[3].replace("twice(1)", "1"))
    kit = next((scene.dir / "out").glob("*.natpylib"))
    user = [scene.file("app2/user.py", "import plain\n\n\ndef __main__() -> int:\n    return plain.inc(1)\n")]
    program = [*ios[:-4], "--emit", "binary"]
    commands = scene.run(*program, "-o", "alone", sources=[alone])
    check(with_arg(commands, "-rpath,@executable_path/Frameworks"), "an app's run-time search path")
    scene.run(*program, "-o", "app/run", "--lib", str(kit), sources=user)
    check((scene.dir / "app" / "Frameworks" / "Kit_no_gc.framework").is_dir(), "the framework is deployed")
    # Without -o, the library is named after --lib-name.
    scene.run(*ios[:-2], "--emit", "shared", "--ccflags", "-mios-version-min=16.0", sources=plain)
    check((scene.dir / "Kit_no_gc.framework" / "Kit_no_gc").is_file(), "the framework has the library's name")


def tool_failures(args) -> None:
    scene = Scene(args, "failures")
    clang, ar = scene.tool("clang++"), scene.tool("ar")
    program = ["--cxx", clang, "--main", "main", "-o", "app"]
    scene.run("--cxx", "/nowhere/clang++", "--main", "main", code=3, expect="toolchain not found: /nowhere/clang++")
    scene.run("--cxx", "no-such-compiler", "--main", "main", code=3, expect="toolchain not found: no-such-compiler")
    scene.run(*program, code=3, FAKE_TOOL_FAIL="util/__init__.cpp",
              expect=("C++ compilation of 'natpy-out/util/__init__.cpp' failed with exit code 9:", "fake failure"))
    scene.run(*program, "--extra-source", scene.file("bad.c"), code=3, FAKE_TOOL_FAIL="bad.c",
              expect="C compilation of '")
    scene.run(*program, code=3, FAKE_TOOL_FAIL="app", expect="C++ linker failed with exit code 9:")
    scene.run(*program, "--rebuild-pch", FAKE_TOOL_FAIL="c++-header", expect="falling back to no PCH")
    scene.run(*program, "--compile-cache", "cache", FAKE_TOOL_FAIL="c++-header", expect="falling back to no PCH")
    # Another build placed the shared PCH while this one was making its own: that one is used.
    commands = scene.run(*program, "--compile-cache", "race-cache", "--out-dir", "race", FAKE_TOOL_RACE="c++-header")
    scene.lacks("falling back to no PCH")
    check(len(with_arg(commands, "-include-pch")) == 3, "every compile loads the other build's PCH")

    # A compiler that leaves out the object or the dependency list: nothing is recorded, so the next build compiles again.
    scene.run(*program, "--out-dir", "quiet", FAKE_TOOL_QUIET="util/__init__.cpp")
    scene.run(*program, "--out-dir", "quiet", expect="2/3 objects up to date")
    scene.run(*program, "--out-dir", "spare", FAKE_TOOL_SPARE="util/__init__.cpp")
    scene.run(*program, "--out-dir", "spare", expect="2/3 objects up to date")
    # A file a compile read that is gone, before the build recorded it or since.
    header = Path(scene.file("read.h"))
    dep = ["--out-dir", "dep", "--compile-cache", "dep-cache"]
    scene.run(*program, *dep, FAKE_TOOL_DEP=str(header))
    header.unlink()
    scene.run(*program, *dep, FAKE_TOOL_DEP=str(header), expect=("0/3 objects up to date", "0/3 objects from the compile"))
    scene.run(*program, *dep, expect="0/3 objects up to date")
    # An output someone changed is linked again.
    scene.file("app", "changed")
    scene.run(*program, *dep)
    scene.lacks("S7: link: up to date")
    # A linker that writes nothing leaves nothing to reuse either.
    scene.run(*program, "--out-dir", "unlinked", "-o", "none", FAKE_TOOL_QUIET="none")
    scene.run(*program, "--out-dir", "unlinked", "-o", "none")
    scene.lacks("S7: link: up to date")

    scene.run(*program, "--linkage", "shared", "--runtime-file", scene.file(f"other/{shared_stdlib_file(args)}"),
              "--out-dir", "clash", code=3, expect="next to the output: they share a file name")

    library = ["--cxx", clang, "--ar", ar, "--emit", "library", "--lib-name", "lib", "--lib-version", "1", "-o"]
    scene.run("--cxx", clang, "--emit", "library", "--lib-name", "plain-ar", "--lib-version", "1", "-o", "out")
    scene.run(*library, "out", "--out-dir", "spare-lib", FAKE_TOOL_SPARE="util/__init__.cpp")
    scene.run(*library, "out", code=3, FAKE_TOOL_FAIL="rcs", expect="archiver failed with exit code 9:")
    scene.run(*library, "out", "--link-input", scene.file("a/liblib.a"), code=3,
              expect="the slot already holds a file named 'liblib.a' (the bundle's own archive)")
    other = scene.file("b/libother.a")
    scene.run(*library, "out", "--link-input", other, "--native-archive", other, "--link-input", scene.file("b/x.o"))
    scene.run(*library, scene.file("not-a-directory"), code=3, expect="failed to ")
    # Fewer parts than the build before leave none of its behind.
    scene.run(*library, "split", NATPY_ARCHIVE_SPLIT_BYTES="1")
    slot = next((scene.dir / "split").glob("*.natpylib/lib/*/gc"))
    check(len(list(slot.iterdir())) == 2, "one archive per object")
    scene.run(*library, "split")
    check([p.name for p in slot.iterdir()] == ["liblib.a"], "the second part is gone")

    shared = ["--cxx", clang, "--no-stdlib", "--no-gc", "--emit", "shared", "--lib-name", "s"]
    plain = [scene.file("lib/plain.py", PLAIN)]
    scene.run(*shared, "--out-dir", "s1", sources=plain, code=3, FAKE_TOOL_FAIL="-shared", expect="C++ linker failed")
    scene.run(*shared[:-4], "--emit", "library", "--linkage", "shared", "--lib-name", "s", "--lib-version", "1", "-o",
              "sl", "--out-dir", "s2", sources=plain, code=3, FAKE_TOOL_FAIL="-shared", expect="C++ linker failed")
    scene.run(*shared[:-4], "--emit", "library", "--linkage", "shared", "--lib-name", "s", "--lib-version", "1", "-o",
              "sl", "--out-dir", "s2", "-g", sources=plain)
    scene.run(*shared, "--export-ldflag", "${NATPY_E2E_UNSET}", "--out-dir", "s1", sources=plain, code=2,
              expect="--export-ldflag: ")
    commands = scene.run(*shared, "--export-ldflag", "${NATPY_E2E_FLAG}", "--export-ldflag", "${NATPY_E2E_EMPTY}",
                         "--out-dir", "s1", sources=plain, NATPY_E2E_FLAG="-lspecial", NATPY_E2E_EMPTY="")
    check(with_arg(with_arg(commands, "-shared"), "-lspecial"), "a shared library links what it exports")
    # An Android library links the static bundles and keeps them to itself (shared-libraries.md section 3f).
    commands = scene.run(*shared, "--target", "android-x86_64", "--out-dir", "s3", "-o", "android/libs.so", sources=plain)
    check(with_arg(with_arg(commands, "-shared"), "-Wl,--exclude-libs,ALL"), "an Android library exports no archive's symbols")
    check(with_arg(with_arg(commands, "-c"), "-fPIC"), "its modules are position-independent")


def blocked_outputs(args) -> None:
    """Each generated file with a directory in its place."""
    scene = Scene(args, "blocked")
    clang = scene.tool("clang++")
    plain = [scene.file("lib/plain.py", PLAIN)]
    program = ["--cxx", clang, "--main", "main", "-o", "app"]
    shared = ["--cxx", clang, "--no-stdlib", "--no-gc", "--emit", "shared", "--lib-name", "s"]

    def blocked(file: str, argv: list[str], code: int, expect: str, **run) -> None:
        out = Path("out-" + file.replace("/", "-"))
        (scene.dir / out / file / "x").mkdir(parents=True)
        scene.run(*argv, "--out-dir", str(out), code=code, expect=expect, **run)

    blocked("util/__init__.h", program, 1, "failed to emit 'util': failed to write")
    blocked("util/__init__.cpp", program, 1, "failed to emit 'util': failed to write")
    blocked("__natpy_bootstrap.cpp", program, 3, "__natpy_bootstrap.cpp'")
    blocked("natpy_pch_gc.h", program, 0, "falling back to no PCH")
    blocked("natpy-state/state.json", program, 0, "could not record the build state")
    blocked("__natpy_library.cpp", shared, 3, "__natpy_library.cpp'", sources=plain)
    blocked("natpy_s.h", shared, 3, "natpy_s.h'", sources=plain)
    scene.file("out-unity/__natpy_unity__")
    scene.run(*program, "--unity-build", "8", "--out-dir", "out-unity", code=3, expect="failed to write")
    (scene.dir / "dll" / "natpy_s.h" / "x").mkdir(parents=True)
    scene.run(*shared, "--out-dir", "ok", "-o", "dll/s.so", sources=plain, code=3, expect="failed to write 'dll/natpy_s.h'")
    # What is deployed beside an output, and the output's own name.
    scene.run(*program, "--runtime-file", scene.file("deploy/app"), code=3, expect="it has the output's own name")
    scene.run(*shared, "--runtime-file", scene.file("deploy/s.so"), "--out-dir", "ok", "-o", "deployed/s.so",
              sources=plain, code=3, expect="it has the output's own name")
    scene.run(*program, "--runtime-file", scene.file("deploy/app"), "--no-deploy")
    # The compile cache: a directory natpy cannot use costs the cache, not the build.
    scene.run(*program, "--compile-cache", scene.file("cache-file"), "--out-dir", "cacheless")


def requests(args) -> None:
    """Usage errors found once the program is known, and what stops a build before its first compile."""
    scene = Scene(args, "requests")
    clang = scene.tool("clang++")
    base = ["--cxx", clang]
    scene.run(*base, code=2, expect="--main <module> is required")
    scene.run(*base, "--main", "util", code=2, expect="has no `__main__() -> int` function")
    scene.run(*base, "--main", "main", "-O", "0", sources=[], code=1, expect="no input modules found")
    header = scene.file("inc/util/__init__.h")
    scene.run(*base, "--main", "main", "--include-dir", str(Path(header).parent.parent), code=1,
              expect="has the same include path as")
    scene.run(*base, "--main", "main", "--file-group", "src/none.py", "--group-optimize", "3", code=2,
              expect="matches no source file of this build")
    commands = scene.run(*base, "--main", "main", "--file-group", "src/util.py", "--group-optimize", "3", "--extra-source",
                         scene.file("e.cpp"), "--out-dir", "grouped")
    grouped = with_arg(commands, "util/__init__.cpp")
    check("-O3" in grouped[0] and not with_arg(grouped, "-include-pch"), f"a group's file has its flags and no PCH: {grouped}")
    scene.run("--natpy-no-such-option", code=2)

    # An install whose headers are gone.
    exe = scene.dir / "elsewhere" / "bin" / "natpy"
    exe.parent.mkdir(parents=True)
    os.link(scene.natpy, exe)
    scene.natpy = str(exe)
    plain = [scene.file("lib/plain.py", PLAIN)]
    scene.run(*base, "--no-stdlib", "--emit", "library", "--lib-name", "l", sources=plain, code=3,
              expect="NatPy runtime headers not found")


def bundles(args) -> None:
    """Damaged and mismatched library bundles, and a consumer that compiles one from its sources."""
    scene = Scene(args, "bundles")
    clang, ar = scene.tool("clang++"), scene.tool("ar")
    scene.file("lib/plain.py", PLAIN)
    producer = ["--cxx", clang, "--ar", ar, "--emit", "library", "--lib-name", "lib", "--lib-version", "1", "-o", "out",
                "--embed-source", "--no-stdlib", "--no-gc"]
    scene.run(*producer, sources=[str(scene.dir / "lib")])
    bundle = next((scene.dir / "out").glob("*.natpylib"))
    consumer_source = [scene.file("app/user.py", "from plain import inc\n\n\ndef use() -> int:\n    return inc(1)\n")]
    # The bundle has a no_gc slot only, so a gc consumer compiles its sources.
    consumer = ["--cxx", clang, "--no-stdlib", "--emit", "shared", "--lib-name", "c", "--lib", str(bundle)]
    static = ["--cxx", clang, "--ar", ar, "--no-stdlib", "--emit", "static", "-o", "c.a", "--lib", str(bundle)]
    commands = scene.run(*static, sources=consumer_source, expect="falling back to embedded source")
    check(with_arg(commands, "__lib_src__/0/plain/__init__.cpp"), "the bundle's module is compiled here")
    archived = [c for c in commands if "c.a" in c]
    check(len(archived) == 1 and not with_arg(archived, "-Wl,") and len([a for a in archived[0] if a.endswith(".o")]) == 2,
          f"one archive of both modules' objects, and no link: {archived}")
    check(not with_arg(scene.run(*static, sources=consumer_source, expect="S7: archive: up to date"), "c.a"),
          "an unchanged static library is not archived again")
    named = [a if a != "c.a" else "deep/n.a" for a in static]
    scene.run(*named, "--extra-source", scene.file("glue.c", "int glue;"), "--link-input", scene.file("pre.o"),
              sources=consumer_source, expect="S7: archive ok")
    fake_toolchain.install(scene.dir / "path", "ar")
    commands = scene.run(*[a for a in static if a not in ("--ar", ar)], "--no-pch", sources=consumer_source)
    check(with_arg(commands, "c.a"), "without --ar, the archiver on PATH")
    named = [a for a in static if a not in ("-o", "c.a")]
    commands = scene.run(*named, "--lib-name", "named", "--rebuild-pch", sources=consumer_source)
    check(with_arg(commands, "libnamed.a"), "--lib-name names the archive")
    scene.run(*static, "--clean", sources=consumer_source, code=3, expect="archiver failed with exit code", FAKE_TOOL_FAIL="c.a")
    scene.run(*consumer, sources=consumer_source, code=1, expect="is static but this build links shared")
    for part in ("src/plain/__init__.cpp", "include/plain/__init__.h"):
        held = (bundle / part).read_text(encoding="utf-8")
        (bundle / part).unlink()
        scene.run(*static, "--out-dir", "broken", sources=consumer_source, code=3, expect="failed to copy '")
        (bundle / part).write_text(held, encoding="utf-8")
    # A shared library pinned to a dependency that is not the one loaded.
    edit_json(bundle / "natpylib-manifest.json", lambda m: (
        m["compat"].update(linkage="shared"), m.update(dependencies=[{"name": "lib", "version": "0", "headers": "h"}])))
    scene.run(*consumer, "--no-gc", sources=consumer_source, code=1, expect="but this build links 1")


def visual_studio(args) -> None:
    scene = Scene(args, "vcxproj")
    project = ["--windows-toolchain", "msvc", "--vs-version", "2022", "--main", "main", "--emit-vcxproj", "vs"]
    scene.run(*project, "-o", "bin/app", expect="wrote the Visual Studio project ")
    text = (scene.dir / "vs" / "main.vcxproj").read_text(encoding="utf-8")
    check("<TargetExt>.exe" in text and "natpy_pch_gc.h" in text, "a program with its precompiled header")
    scene.run(*project, "--no-pch", "--runtime-file", scene.file("data.bin"))
    check("Create" not in (scene.dir / "vs" / "main.vcxproj").read_text(encoding="utf-8"), "--no-pch has no PCH unit")
    check((scene.dir / "data.bin").is_file(), "the run-time file is deployed")
    plain = [scene.file("lib/plain.py", PLAIN)]
    library = ["--windows-toolchain", "msvc", "--vs-version", "2022", "--no-stdlib", "--no-gc", "--lib-name", "lib",
               "--emit-vcxproj"]
    for name, extra, output in (("dll", ["--emit", "shared", "-o", "bin/lib.dll"], "lib.dll"),
                                ("unnamed", ["--emit", "shared"], "lib_no_gc.dll"),
                                ("bundle", ["--emit", "library", "--linkage", "shared", "-o", "b"], "lib_no_gc.dll"),
                                ("bundle-here", ["--emit", "library", "--linkage", "shared"], "lib_no_gc.dll"),
                                ("ltcg", ["--emit", "library", "-flto"], "lib.lib")):
        scene.run(*library, name, *extra, sources=plain, expect="wrote the Visual Studio project ")
        text = (scene.dir / name / "lib.vcxproj").read_text(encoding="utf-8")
        target, extension = output.rsplit(".", 1)
        check(f"<TargetName>{target}</TargetName>" in text and f"<TargetExt>.{extension}</TargetExt>" in text,
              f"{name} builds {output}")
    scene.run(*library, scene.file("file"), "--emit", "library", sources=plain, code=3, expect="cannot ")
    (scene.dir / "natpy-out" / "natpy_pch_no_gc.h.cpp").unlink(missing_ok=True)
    for blocked in ("natpy_pch_no_gc.h", "natpy_pch_no_gc.h.cpp"):
        (scene.dir / ("out-" + blocked) / blocked / "x").mkdir(parents=True)
        scene.run(*library, "x", "--emit", "library", "--out-dir", "out-" + blocked, sources=plain, code=3,
                  expect="failed to write")
    scene.run(*library, "x", "--emit", "shared", "-o", "own/own.dll", "--runtime-file", scene.file("dir/own.dll"),
              sources=plain, code=3, expect="it has the output's own name")


CHECKS = [msvc_program, msvc_libraries, gcc_program, ccache, unity, frameworks, tool_failures, blocked_outputs, requests, bundles,
          visual_studio]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    if os.name == "nt":
        print("SKIP: the stand-in compilers are scripts, which Windows cannot run as executables")
        return 0
    reset_workdir(Path(args.workdir))

    def outcome(run) -> str:
        try:
            run(args)
            return ""
        except Exception as error:  # noqa: BLE001 -- one broken check must not hide the others
            return str(error) if isinstance(error, Failure) else traceback.format_exc()

    # Each check has a directory of its own, so they run side by side on the CPUs the harness granted (testing.md §9).
    with ThreadPoolExecutor(int(os.environ.get("NATPY_JOBS") or 4)) as pool:
        outcomes = list(pool.map(outcome, CHECKS))
    for run, failure in zip(CHECKS, outcomes):
        print(f"FAIL: {run.__name__}: {failure}" if failure else f"PASS: {run.__name__}")
    return 1 if any(outcomes) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
