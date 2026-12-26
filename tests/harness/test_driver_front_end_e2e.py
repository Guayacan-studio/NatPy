#!/usr/bin/env python3
"""What natpy's driver decides before any C++ compiler runs (pipeline.md sections 4 and 7, cli.md section 4).

Every build here is a `-c` or a `--check`, so the script needs no toolchain: how an incremental front end falls back to a
cold one, which names a package's submodules hide, and the modes of the command line that build nothing. Each fallback is
compared with a cold build of the same sources. test_incremental_e2e.py covers what an incremental build does to objects.

Usage:
    python3 tests/harness/test_driver_front_end_e2e.py --natpy build/natpy
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args, reset_workdir

DEFAULT_WORKDIR = REPO_ROOT / ".natpy-test-work" / "driver-front-end-e2e"
TAG = "test_driver_front_end_e2e"


class Failure(Exception):
    pass


class Scene:
    """One scratch directory with sources under `src`, and natpy run in it."""

    def __init__(self, args, name: str, sources: dict[str, str]) -> None:
        self.natpy = str(Path(args.natpy).resolve())
        self.dir = Path(args.workdir).resolve() / name
        self.output = ""
        self.stdout = ""
        self.write(sources)

    def write(self, sources: dict[str, str]) -> None:
        for name, text in sources.items():
            path = self.dir / "src" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")

    def natpy_run(self, *argv: str, code: int = 0, expect: str | tuple[str, ...] = (), cwd: Path | None = None,
                  **env: str) -> str:
        """Runs natpy; its exit code must be `code` and its output must hold `expect`. Returns the output."""
        command = [self.natpy, "--color", "off", *argv]
        print(f"[{TAG}] running: " + " ".join(command))
        base = {k: v for k, v in os.environ.items() if k not in ("NATPY_VERIFY_IR", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              cwd=cwd or self.dir, env={**base, **env})
        self.stdout, self.output = proc.stdout, proc.stdout + proc.stderr
        if proc.returncode != code:
            raise Failure(f"exit code {proc.returncode}, expected {code}\n{self.tail()}")
        for text in (expect,) if isinstance(expect, str) else expect:
            check(text in self.output, f"the output lacks {text!r}\n{self.tail()}")
        return self.output

    def tail(self) -> str:
        return "\n".join(line[:400] for line in self.output.splitlines()[-25:])

    def emit(self, *options: str, out: str = "out", code: int = 0, expect: str | tuple[str, ...] = (), **env: str) -> str:
        return self.natpy_run("-v", "-c", "-I", "src", "src", "--out-dir", out, *options, code=code, expect=expect, **env)

    def emitted(self, out: str) -> dict[str, bytes]:
        root = self.dir / out
        return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
                if p.suffix in (".h", ".cpp") and "natpy-state" not in p.parts}

    def same_as_cold(self, *options: str) -> None:
        self.emit("--no-incremental", *options, out="cold")
        check(self.emitted("out") == self.emitted("cold"), "the incremental output differs from a cold build's")


def check(condition: object, what: str) -> None:
    if not condition:
        raise Failure(what)


LEAF = "LIMIT: int = 3\n\n\ndef twice(x: int) -> int:\n    return x * 2\n"
MID = "from leaf import twice\n\n\ndef quad(x: int) -> int:\n    return twice(twice(x))\n"
MAIN = "from mid import quad\n\n\ndef __main__() -> int:\n    return quad(1)\n"
REUSED = "S4-S5.5: reused {} modules"


def check_reuse_and_fallbacks(args) -> None:
    scene = Scene(args, "fallbacks", {"leaf.py": LEAF, "mid.py": MID, "main.py": MAIN})
    scene.emit("--main", "main")
    scene.emit("--main", "main", expect=REUSED.format("3/3"))
    # A module the last build did not have, an emitted header someone edited, and a saved interface that is gone, cut
    # short or another text: each one runs that module's front end again.
    scene.write({"extra.py": LEAF})
    scene.emit("--main", "main", expect=REUSED.format("3/4"))
    header = scene.dir / "out" / "leaf" / "__init__.h"
    source = header.with_suffix(".cpp")
    for path in (header, source):
        path.write_text("// edited\n", encoding="utf-8")
        scene.emit("--main", "main", expect=REUSED.format("3/4"))
    check("// edited\n" not in (header.read_text(encoding="utf-8"), source.read_text(encoding="utf-8")),
          "an edited file was not written again")
    interface = next((scene.dir / "out" / "natpy-state").rglob("leaf*.ntpi"))
    for damage in (lambda: interface.unlink(), lambda: interface.write_bytes(interface.read_bytes()[:40])):
        damage()
        scene.emit("--main", "main", expect=REUSED.format("3/4"))
    scene.same_as_cold("--main", "main")

    # An error in S4, in S5 or in an analysis after them is the one a cold build reports, and is forgotten once fixed.
    for name, text, message in (
            ("mid.py", MID.replace("x: int", "x: Missing"), "Missing"),
            ("mid.py", MID.replace("twice(twice(x))", "'text'"), "error:"),
            ("mid.py", MID.replace("    return", "    if x > 1:\n        y = 1\n    return y +"), "possibly unbound")):
        scene.write({name: text})
        scene.emit("--main", "main", code=1, expect=message)
        reported = [line for line in scene.output.splitlines() if ": error:" in line]
        scene.emit("--main", "main", "--no-incremental", out="failed", code=1)
        check(reported == [line for line in scene.output.splitlines() if ": error:" in line], "another error than a cold build's")
        scene.write({name: MID})
        scene.emit("--main", "main", expect=REUSED.format("4/4"))

    # A check only looks; it reuses the same state, and the ownership pass may be off.
    scene.natpy_run("-v", "--check", "-I", "src", "src", "--out-dir", "out", "--main", "main", expect="--check: all modules passed")
    for _ in range(2):
        scene.emit("--main", "main", "-fno-refcount-opt", out="plain")
    check(REUSED.format("4/4") in scene.output, "-fno-refcount-opt does not reuse the front end")
    # The checks of the typed IR run on request (cli.md: anything but empty or `0`) and change nothing.
    for value in ("1", "0", ""):
        scene.emit("--main", "main", out="verified" + value, NATPY_VERIFY_IR=value)
        check(scene.emitted("verified" + value) == scene.emitted("cold"), f"NATPY_VERIFY_IR={value!r} changed the output")


PROTOCOL = """from typing import Protocol, runtime_checkable


@runtime_checkable
class Shape(Protocol):
    def area(self) -> int: ...


def is_shape(value: object) -> bool:
    return isinstance(value, Shape)
"""


def check_clean_of_a_damaged_state(args) -> None:
    scene = Scene(args, "clean", {"leaf.py": LEAF})
    scene.emit()
    mine = scene.dir / "mine" / "notes.txt"
    mine.parent.mkdir()
    mine.write_text("mine", encoding="utf-8")
    state = scene.dir / "out" / "natpy-state" / "state.json"
    document = json.loads(state.read_text(encoding="utf-8"))
    recorded = scene.dir / "out" / "old.o"
    recorded.write_text("", encoding="utf-8")
    # --clean removes what the state records by absolute path, and nothing relative to where it runs.
    document["files"] = ["mine", ".", "", 7, None, ["mine"], str(recorded)]
    state.write_text(json.dumps(document), encoding="utf-8")
    scene.emit("--clean")
    check(mine.is_file(), "--clean removed a path relative to the working directory")
    check(not recorded.exists(), "--clean left a recorded file")


def check_protocol_fallback(args) -> None:
    # A class in a module that does not import the protocol makes its test wrong: only the whole program shows it.
    scene = Scene(args, "protocol", {"shapes.py": PROTOCOL, "other.py": "class Box:\n    def side(self) -> int:\n        return 1\n"})
    scene.emit("--main", "shapes")
    scene.write({"other.py": "class Box:\n    def area(self) -> int:\n        return 1\n"})
    scene.emit("--main", "shapes", code=1, expect="Shape")


PACKAGE = """from pkg import loose
from pkg.origin import Box, Size, limit, thing, renamed as alias
import pkg.origin


class Kind:
    pass


def helper() -> int:
    return 1


value: int = 2


def total() -> int:
    return loose.one() + pkg.origin.thing()
"""
ORIGIN = """from dataclasses import dataclass

type Size = int
limit: int = 3


@dataclass
class Box:
    side: int = 1


def thing() -> int:
    return 1


def renamed() -> int:
    return 2
"""
# The package's own names win over submodules of the same name; `loose` is only a submodule.
QUALIFIED = """import pkg
import string
import cython
import array
import os
import deco
import pkg.origin as origin
from io import StringIO
from os import PathLike, getcwd
from pkg import Kind, helper, value, loose, alias
from string import digits


@deco.logged
def run(x: int) -> int:
    return x


def __main__() -> int:
    k: Kind = pkg.Kind()
    n: cython.longlong = 1
    codes: array.array[int] = array.array("i", [1])
    box: pkg.Box = deco.deepcopy(pkg.Box())
    print(string.digits, digits, isinstance("x", PathLike), codes, pkg.limit)
    print(os.path.basename("a/b"), getcwd() != "", StringIO("x").read())
    size: pkg.Size = 1
    same: origin.Size = size
    return run(n + same + box.side + origin.thing() + pkg.helper() + pkg.value + pkg.thing() + pkg.alias() + pkg.loose.one() + helper() + value + loose.one() + alias())
"""
DECO = """from functools import wraps
from typing import Callable


def logged[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    @wraps(f)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return f(*args, **kwargs)
    return wrapper
"""


def check_submodule_names(args) -> None:
    one = "def one() -> int:\n    return 1\n"
    sources = {"main.py": QUALIFIED, "impl.py": DECO, "deco.py": "from copy import deepcopy\nfrom impl import logged\n",
               "pkg/__init__.py": PACKAGE,
               "pkg/origin.py": ORIGIN}
    for name in ("pkg/loose", "pkg/helper", "pkg/value", "pkg/Kind", "pkg/thing", "pkg/alias",
                 "string/digits", "os/PathLike", "os/getcwd", "io/StringIO"):
        sources[name + ".py"] = one
    scene = Scene(args, "names", sources)
    scene.emit("--main", "main")
    emitted = b"".join(scene.emitted("out").values()).decode("utf-8", "replace")
    check(" pkg::loose::one()" in emitted, "pkg.loose does not name the submodule")
    check("pkg::helper::one()" not in emitted, "pkg.helper names the submodule, not the function")
    scene.emit("--main", "main", expect=f"reused {len(sources)}/{len(sources)} modules")
    # A build tree finds its bridge script from the repository only.
    tools = scene.dir / "tools"
    tools.mkdir()
    shutil.copy(REPO_ROOT / "tools" / "natpy_ast_dump.py", tools)
    scene.emit("--main", "main", "--ast-bridge", "python", out="python")
    check(scene.emitted("python") == scene.emitted("out"), "the two AST bridges give different output")


def check_without_stdlib(args) -> None:
    # `copy`, which natpy knows by itself, needs no stdlib that holds it, and the root of a
    # dotted import need not be a module: a parameter of its name is only that parameter.
    main = "import facade\nimport space.leaf\n\n\ndef both(x: int) -> int:\n    return facade.deepcopy(x) + space.leaf.twice(x)\n"
    main += "\n\nclass Box:\n    side: int = 1\n\n\ndef side_of(space: Box) -> int:\n    return space.side\n"
    scene = Scene(args, "no-stdlib", {"main.py": main, "space/leaf.py": LEAF,
                                      "facade.py": "from copy import deepcopy\n"})
    for reused in ("", REUSED.format("3/3")):
        scene.emit("--no-stdlib", expect=reused)


def check_modes_without_a_build(args) -> None:
    scene = Scene(args, "modes", {"leaf.py": LEAF})
    scene.natpy_run("--help", expect=("Usage: natpy", "--check-lock"))
    scene.natpy_run("--version", expect="AST bridge")
    scene.natpy_run("--lock", "x", code=2, expect="natpy: --lock needs --check-lock")
    scene.natpy_run("--host-flags", "--check", code=2, expect="--host-flags cannot be combined with --check")
    library = ("--emit", "library", "--lib-name", "leaf", "-I", "src", "src", "--no-stdlib")
    # What a version has to be before a library is built; a check has none to publish.
    scene.natpy_run("--require-tag", "v1", "--check", "-I", "src", "src", code=2, expect="it needs --emit library")
    scene.natpy_run("--lib-version", "1.1", "--require-tag", "v1", *library, code=2, expect="--require-tag: version '1.1' is not")
    scene.natpy_run("--lib-version", "git", *library, "--check")
    git = {"GIT_CEILING_DIRECTORIES": str(scene.dir.parent), "GIT_CONFIG_GLOBAL": os.devnull}
    scene.natpy_run("--lib-version", "git", *library, code=2, expect="git describe failed", **git)

    def run_git(*argv: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv], cwd=scene.dir, check=True,
                       capture_output=True, env={**os.environ, **git})

    run_git("init", "-q")
    run_git("add", "src")
    run_git("commit", "-q", "-m", "x")
    scene.natpy_run("--lib-version", "git", "--require-tag", "v1", *library, code=2,
                    expect=("warning: no tag is reachable", "--require-tag: "), **git)

    # --check-lock: the lock it is given, the one here, the one beside the project; and one that is no lock.
    stale = '[[package]]\nname = "natpy-compiler"\nversion = "0.1"\n\n[[package]]\nname = "natpy-stdlib"\nversion = "0.2"\n'
    agreeing = stale.replace('"0.2"', '"0.1"')
    scene.natpy_run("--check-lock", code=2, expect="no uv.lock in the working directory")
    (scene.dir / "pyproject.toml").write_text("[project]\nname = \"x\"\n", encoding="utf-8")
    scene.natpy_run("--check-lock", code=2, expect="no uv.lock in the working directory")
    lock = scene.dir / "uv.lock"
    lock.write_text(stale, encoding="utf-8")
    for where in (scene.dir, scene.dir / "src"):
        scene.natpy_run("--check-lock", code=1, expect="uv.lock:7: error: natpy-stdlib is 0.2 but", cwd=where)
    scene.natpy_run("--check-lock", "--error-format", "json", code=1)
    records = [json.loads(line) for line in scene.stdout.splitlines()]
    check(records and records[-1]["line"] == 7 and records[-1]["severity"] == "error", f"unexpected records {records}")
    version = scene.natpy_run("--version").split()[1]
    lock.write_text(agreeing, encoding="utf-8")
    if "-" in version or version == "unknown":   # a development build compares the locked entries with each other
        scene.natpy_run("--check-lock", expect="2 locked NatPy distribution(s) agree")
    lock.write_text("[[package]\n", encoding="utf-8")
    scene.natpy_run("--check-lock", code=2, expect="is not valid TOML")
    scene.natpy_run("--check-lock", "--lock", "none.lock", code=2, expect="cannot read the lock 'none.lock'")

    # A bug report, whatever stopped natpy: here a working directory that is gone.
    if os.name != "nt":
        project = scene.dir / "project"
        (project / "src").mkdir(parents=True)
        (project / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "1"\n[tool.natpy]\ntarget = "t"\n', encoding="utf-8")
        command = f'mkdir gone && cd gone && rmdir ../gone && exec "$0" --project "$1" --emit-vcxproj vs'
        proc = subprocess.run(["sh", "-c", command, scene.natpy, str(project)], capture_output=True, text=True, cwd=scene.dir)
        check(proc.returncode == 4 and "natpy: internal error: " in proc.stderr, f"exit {proc.returncode}: {proc.stderr}")


CHECKS = (check_reuse_and_fallbacks, check_clean_of_a_damaged_state, check_protocol_fallback, check_submodule_names,
          check_without_stdlib, check_modes_without_a_build)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser, DEFAULT_WORKDIR)
    args = parser.parse_args(argv)
    reset_workdir(Path(args.workdir))

    def outcome(run) -> str:
        try:
            run(args)
            return ""
        except Exception as error:  # noqa: BLE001 -- one broken check must not hide the others
            return str(error) if isinstance(error, Failure) else traceback.format_exc()

    with ThreadPoolExecutor(int(os.environ.get("NATPY_JOBS") or 4)) as pool:
        outcomes = list(pool.map(outcome, CHECKS))
    for run, failure in zip(CHECKS, outcomes):
        print(f"FAIL: {run.__name__}: {failure}" if failure else f"PASS: {run.__name__}")
    return 1 if any(outcomes) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
