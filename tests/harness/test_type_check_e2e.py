#!/usr/bin/env python3
"""Static type-check (S5) end-to-end diagnostics test.

Compiles one project with `natpy --check --error-format json` and asserts the
exact set of diagnostics: every ill-typed flow, expression and name is a
NatPy diagnostic (never a C++ backend error), and the well-typed shapes next
to them -- subclass upcasts, numeric promotion, boxing into `object`,
nullable slots, joined container literals, callable objects -- produce
nothing.

Expected diagnostics are the `# ERR <substring>` markers in the source below:
the diagnostic reported on that line must contain the substring.

Every file of `tests/check/` is held to the same markers, one per diagnostic of
the line, and its functions without a marker are built together: what the
checker accepts must compile.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import linker

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

SRC = '''from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Callable, Iterator, Sequence, SupportsIndex


class Animal:
    def name(self) -> str:
        return "animal"


class Cat(Animal):
    n: int

    def __init__(self) -> None:
        self.n = 1

    def m(self, x: int) -> int:
        return x


class Dog(Animal):
    pass


class Adder:
    def __call__(self, x: int) -> int:
        return x + 1


def take_cat(c: Cat) -> int:
    return 1


def take_int(x: int) -> int:
    return x


def take_float(x: float) -> float:
    return x


def take_index(i: SupportsIndex) -> int:
    return i.__index__()


def gen() -> Iterator[int]:
    yield 1


def seq_total(xs: Sequence[int]) -> int:
    return len(xs)


def returns_int() -> int:
    return "s"  # ERR 'str' is not assignable to 'int'


def assignments(c: Cat, k: int, s: str, xs: list[int], d: dict[str, int]) -> None:
    a: Cat = Dog()  # ERR 'Dog' is not assignable to 'Cat'
    b: int = "x"  # ERR 'str' is not assignable to 'int'
    f: float = "1.5"  # ERR 'str' is not assignable to 'float'
    c.n = "q"  # ERR 'str' is not assignable to 'int'
    xs[0] = "a"  # ERR 'str' is not assignable to 'int'
    t: tuple[int, str] = (1, 2)  # ERR 'tuple[int, int]' is not assignable to 'tuple[int, str]'
    x: int = 1 if k else "a"  # ERR 'str' is not assignable to 'int'
    ys: list[int] = ["a"]  # ERR 'str' is not assignable to 'int'
    zs: dict[str, int] = {"a": "b"}  # ERR 'str' is not assignable to 'int'
    ws: list[int] = [str(i) for i in range(3)]  # ERR 'str' is not assignable to 'int'
    g: Callable[[int], int] = lambda v: "s"  # ERR 'str' is not assignable to 'int'
    _ = d[1]  # ERR 'int' is not assignable to 'str'
    d[1] = 2  # ERR 'int' is not assignable to 'str'


def arguments(c: Cat, k: int) -> None:
    take_cat(Dog())  # ERR 'Dog' is not assignable to 'Cat'
    take_int("s")  # ERR 'str' is not assignable to 'int'
    take_int(x="s")  # ERR 'str' is not assignable to 'int'
    take_int(1.5)  # ERR 'float' is not assignable to 'int'
    c.m("x")  # ERR 'str' is not assignable to 'int'
    take_index(3)  # ERR 'int' is not assignable to '_SupportsIndex'
    _ = range("a")  # ERR 'str' is not assignable to 'int'


def expressions(c: Cat, k: int, s: str) -> None:
    _ = -s  # ERR bad operand type for unary -
    _ = k < s  # ERR '<' not supported between 'int' and 'str'
    _ = k()  # ERR 'int' object is not callable
    _ = [1, "a"][0] + 1  # ERR no matching operator overload for 'object + int'
    _ = not_defined + 1  # ERR name 'not_defined' is not defined
    _ = c.n.foo  # ERR 'int' object has no attribute 'foo'
    _ = k.numerator()  # ERR 'int' object has no attribute 'numerator'
    _ = c[0]  # ERR 'Cat' object is not subscriptable
    _ = c.missing  # ERR 'Cat' object has no attribute 'missing'
    for q in 5:  # ERR 'int' object is not iterable
        pass
    _ = k == s  # ERR cannot compare incompatible types 'int' and 'str'
    _ = s != [1]  # ERR cannot compare incompatible types 'str' and 'list[int]'
    _ = Cat.n  # ERR 'Cat.n' is an instance field
    _ = Cat.nope  # ERR type object 'Cat' has no attribute 'nope'
    _ = seq_total(gen())  # ERR a generator of 'int' is not assignable to '_Sequence[int]'


class Shape(ABC):
    @abstractmethod
    def area(self) -> int: ...

    @property
    @abstractmethod
    def sides(self) -> int: ...


class Square(Shape):
    def area(self) -> int:
        return 1

    @property
    def sides(self) -> int:
        return 4


class Blob(Shape):
    def area(self) -> int:
        return super().area  # ERR 'super().area' can only be called


class Marker(ABC):
    pass


def names[T: Animal](xs: list[T]) -> list[T]:
    return xs


def objects() -> list[object]:
    return []


def slots_and_members(anything: object, maybe: Cat | None, xs: list[object]) -> None:
    a: list[int] = objects()  # ERR cannot convert 'list[object]' to 'list[int]'
    b: str = anything  # ERR 'object' is not assignable to 'str'
    d: tuple[int, int] = lambda: 1  # ERR is not assignable to 'tuple[int, int]'
    e: Callable[[], Cat] = lambda: maybe  # ERR value may be None: 'Cat | None'
    f: list[int | None] = [maybe]  # ERR 'Cat' is not assignable to 'int'
    names([1])  # ERR does not satisfy the bound
    xs.append(maybe)  # ERR None
    Shape()  # ERR cannot instantiate abstract class 'Shape'
    Blob()  # ERR it does not implement the abstract method 'sides'
    int.nosuch  # ERR type object 'int' has no attribute 'nosuch'
    math.pi = 3.0  # ERR cannot assign 'math.pi' from another module
    math.pi += 1.0  # ERR cannot assign 'math.pi' from another module


def well_typed_members() -> int:
    shape: Shape = Square()
    pets: list[Animal] = names([])
    return shape.area() + shape.sides + len(pets) + int(Marker() is None)


def well_typed(c: Cat, k: int, flag: bool) -> float:
    a: Animal = c
    pets: list[Animal] = [Cat(), Dog()]
    mixed = [Cat(), Dog()]
    anything: list[object] = [1, "a", c]
    maybe: list[int | None] = [1, None]
    counts = {"a": 1, "b": 2}
    nested: dict[str, list[Animal]] = {"c": [Cat()], "d": []}
    total: float = take_float(k) + take_float(flag)
    f: Callable[[int], int] = Adder()
    g: Callable[[int], int] = take_int
    pick: Animal = c if flag else Dog()
    for p in pets:
        _ = p.name()
    joined = {i: (Cat() if i else Dog()) for i in range(2)}
    either = c if flag else Dog()
    boxed: object = "a"
    same = k == 2.0 and boxed == "a"
    summed = sum(gen()) + sum(v * 0.5 for v in gen()) + len(joined) + len(either.name())
    return total + summed + int(same) + len(mixed) + len(anything) + len(maybe) + len(counts) + len(nested) + f(1) + g(2) + len(a.name()) + len(pick.name())


def __main__() -> int:
    return 0
'''

MARKER = re.compile(r"# ERR (.+?)\s*$")


def expected(text: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for lineno, line in enumerate(text.splitlines(), start=1):
        m = MARKER.search(line)
        if m:
            out[lineno] = m.group(1)
    return out


def run_check(natpy: str, work: Path) -> tuple[list[tuple[int, str]], str]:
    src = work / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "tc_errors.py").write_text(SRC, encoding="utf-8")
    cmd = [natpy, "--check", "--error-format", "json", str(src), "--main", "tc_errors", "--cache-dir", str(work / "cache")]
    p = subprocess.run(cmd, cwd=REPO_ROOT, env=dict(os.environ), capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    got: list[tuple[int, str]] = []
    for raw in (p.stdout + "\n" + p.stderr).splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if d.get("severity") == "error" and "line" in d and d.get("file", "").endswith("tc_errors.py"):
            got.append((d["line"], d["message"]))
    return got, p.stdout + p.stderr


CHECK_DIR = REPO_ROOT / "tests" / "check"
MARKERS = re.compile(r"# ERR (.*?)(?=  # ERR |$)", re.MULTILINE)


def check_file(natpy: str, path: Path) -> list[str]:
    """The differences between the diagnostics natpy gives for `path` and its markers."""
    p = subprocess.run([natpy, "--check", "--error-format", "json", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    got = [(d["line"], d["message"]) for raw in (p.stdout + p.stderr).splitlines() if raw.startswith("{")
           for d in [json.loads(raw)] if d.get("severity") == "error" and "line" in d]
    lines = path.read_text(encoding="utf-8").splitlines()
    want = [(i, m.strip()) for i, line in enumerate(lines, start=1) for m in MARKERS.findall(line)]
    where = f"{path.name}:"
    failures = [f"{where}{line}: missing: {sub}" for line, sub in want
                if not any(at == line and sub in message for at, message in got)]
    failures += [f"{where}{at}: unexpected: {message}" for at, message in got
                 if not any(line == at and sub in message for line, sub in want)]
    return failures if want or not got else failures + [f"{where} no marker"]


def accepted_part(path: Path) -> str:
    """The module without the functions that hold a marker."""
    parts = re.split(r"\n{3}(?=(?:async )?def )", path.read_text(encoding="utf-8").rstrip("\n"))
    return "\n\n\n".join(part for part in parts if not MARKERS.search(part)) + "\n"


def check_directory(args: argparse.Namespace) -> list[str]:
    paths = sorted(CHECK_DIR.glob("*.py"))
    failures = [f for path in paths for f in check_file(args.natpy, path)]
    src = Path(args.workdir) / "accepted"
    src.mkdir(parents=True, exist_ok=True)
    for path in paths:
        (src / path.name).write_text(accepted_part(path), encoding="utf-8")
    cmd = [args.natpy, str(src), "--main", paths[0].stem, "--no-gc", "-O0", "--out-dir", str(src / "out"),
           "-o", str(src / "program"), *linker.NATPY_FLAGS]
    if args.cxx:
        cmd += ["--cxx", args.cxx]
    if args.windows_toolchain:
        cmd += ["--windows-toolchain", args.windows_toolchain]
    built = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if built.returncode != 0:
        failures.append("the accepted functions do not compile:\n" + (built.stdout + built.stderr)[:4000])
    print(f"[type_check] {len(paths)} files of tests/check")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx")
    ap.add_argument("--ar")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    want = expected(SRC)
    got, raw = run_check(args.natpy, Path(args.workdir))
    failures: list[str] = []
    for line, sub in sorted(want.items()):
        if not any(g_line == line and sub in msg for g_line, msg in got):
            failures.append(f"missing diagnostic at line {line}: ...{sub}...")
    for g_line, msg in got:
        if g_line not in want:
            failures.append(f"unexpected diagnostic at line {g_line}: {msg}")
    failures += check_directory(args)
    print(f"[type_check] expected {len(want)}, got {len(got)}")
    if failures:
        print(raw[-3000:])
        print("FAIL: type-check diagnostics differ:")
        for f in failures:
            print("  - " + f)
        return 1
    print("PASS: type-check diagnostics")
    return 0


if __name__ == "__main__":
    sys.exit(main())
