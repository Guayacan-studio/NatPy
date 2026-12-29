#!/usr/bin/env python3
"""Assignability matrix end-to-end test (S5).

Crosses every source type with every target type, in each way a value can reach a typed slot, and holds natpy to two
rules: `--check` reports exactly the flows the independent relation below (`assignable`) forbids, and a program made
of flows it accepts compiles. A forbidden flow that is accepted would only fail in the C++ backend, which is never an
acceptable way to reject a program (docs/04-compiler-internals/pipeline.md, S5).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import linker

PRELUDE = '''from __future__ import annotations

from collections.abc import Callable, Sequence


class A:
    pass


class B(A):
    pass


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


def same[T](x: T) -> T:
    return x


'''

# A type is its constructor name and its arguments; `| None` is ("opt", t).
Type = tuple


def ty(name: str, *args: Type) -> Type:
    return (name, *args)


INT, FLOAT, BOOL, STR, OBJ, A, B = (ty(n) for n in ("int", "float", "bool", "str", "object", "A", "B"))

TYPES: list[Type] = [
    INT, FLOAT, BOOL, STR, OBJ, A, B, ty("opt", A), ty("opt", INT), ty("opt", OBJ),
    ty("list", INT), ty("list", STR), ty("list", OBJ), ty("list", A), ty("list", B), ty("list", ty("list", INT)),
    ty("dict", STR, INT), ty("dict", STR, OBJ), ty("set", INT), ty("set", OBJ),
    ty("Sequence", INT), ty("Sequence", A), ty("Sequence", OBJ),
    ty("tuple", INT, STR), ty("tuple", OBJ, OBJ), ty("vartuple", INT), ty("vartuple", OBJ),
    ty("Callable", INT), ty("Callable", OBJ), ty("Callable", B), ty("Box", A), ty("Box", B),
]


def spell(t: Type) -> str:
    name, args = t[0], [spell(a) for a in t[1:]]
    if name == "opt":
        return f"{args[0]} | None"
    if name == "vartuple":
        return f"tuple[{args[0]}, ...]"
    if name == "Callable":
        return f"Callable[[], {args[0]}]"
    return f"{name}[{', '.join(args)}]" if args else name


def assignable(s: Type, t: Type) -> bool:
    """Whether a value of static type `s` fits a slot of type `t`."""
    if s == t:
        return True
    if s[0] == "opt":
        return t[0] == "opt" and assignable(s[1], t[1])
    if t[0] == "opt":
        return assignable(s, t[1])
    if t == OBJ:
        return True
    if (s, t) in ((BOOL, INT), (BOOL, FLOAT), (INT, FLOAT), (B, A)):
        return True
    if t[0] == "Sequence":
        if s == STR:
            return assignable(STR, t[1])
        return s[0] in ("list", "vartuple", "tuple", "Sequence") and all(assignable(a, t[1]) for a in s[1:])
    if t[0] == "vartuple":  # built from a fixed tuple; one `tuple[T, ...]` never becomes another (tuple.md §6)
        return s[0] == "tuple" and all(assignable(a, t[1]) for a in s[1:])
    if t[0] == s[0] and t[0] in ("tuple", "Callable"):
        return len(s) == len(t) and all(assignable(a, b) for a, b in zip(s[1:], t[1:]))
    return False  # list, dict, set and Box are invariant, and nothing else is related


# Where the value comes from ({v}, given a `mk: Callable`-free maker `{m}()` and a parameter `p`) ...
SOURCES = {"call": "{m}()", "variable": "p", "generic_call": "same(p)", "ternary": "({m}() if c else p)"}
# ... and the statement that puts it into a slot of type {t}. Each is the whole body of its own function.
SLOTS = {
    "declared": ["x: {t} = {v}"],
    "rebound": ["x: {t} = d", "x = {v}"],
    "argument": ["take_{j}({v})"],
    "keyword": ["take_{j}(x={v})"],
    "returned": ["return {v}"],
    "field": ["h.f = {v}"],
    "display": ["x: list[{t}] = [{v}]"],
    "append": ["xs.append({v})"],
    "dict_value": ["m['k'] = {v}"],
    "constructor": ["Holder_{j}({v})"],
    "lambda_result": ["g: Callable[[], {t}] = lambda: {v}"],
}


def program(cases: list[tuple[int, int, str, str]]) -> tuple[str, dict[int, tuple[int, int, str, str]]]:
    out = [PRELUDE]
    for i, t in enumerate(TYPES):
        s = spell(t)
        out.append(f"def make_{i}() -> {s}:\n    raise ValueError()\n\n\n"
                   f"def take_{i}(x: {s}) -> None:\n    pass\n\n\n"
                   f"class Holder_{i}:\n    f: {s}\n\n    def __init__(self, f: {s}) -> None:\n        self.f = f\n\n\n")
    line = "".join(out).count("\n") + 1
    where: dict[int, tuple[int, int, str, str]] = {}
    for n, case in enumerate(cases):
        i, j, source, slot = case
        s, t = spell(TYPES[i]), spell(TYPES[j])
        value = SOURCES[source].format(m=f"make_{i}")
        result = t if slot == "returned" else "None"
        body = [b.format(t=t, j=j, v=value) for b in SLOTS[slot]]
        text = (f"def case_{n}(p: {s}, c: bool, d: {t}, h: Holder_{j}, xs: list[{t}], m: dict[str, {t}]) "
                f"-> {result}:\n" + "".join(f"    {b}\n" for b in body) + "\n\n")
        where[line + len(body)] = case
        out.append(text)
        line += text.count("\n")
    out.append("def __main__() -> int:\n    return 0\n")
    return "".join(out), where


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("CLICOLOR_FORCE", "FORCE_COLOR")}
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def show(case: tuple[int, int, str, str]) -> str:
    i, j, source, slot = case
    return f"{spell(TYPES[i])} -> {spell(TYPES[j])} ({source}, {slot})"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx")
    ap.add_argument("--ar")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()
    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)

    pairs = [(i, j) for i in range(len(TYPES)) for j in range(len(TYPES))]
    failures: list[str] = []
    # One module per slot, checked at once: natpy checks the modules of a project in parallel.
    where: dict[tuple[str, int], tuple[int, int, str, str]] = {}
    paths: list[str] = []
    for slot in SLOTS:
        src, lines = program([(i, j, source, slot) for i, j in pairs for source in SOURCES])
        path = work / f"flows_{slot}.py"
        path.write_text(src, encoding="utf-8")
        paths.append(str(path))
        where.update({(path.name, line): case for line, case in lines.items()})
    checked = run([args.natpy, "--check", "--error-format", "json", *paths, "--main", "flows_declared"])
    reported: dict[tuple[str, int], str] = {}
    for text in (checked.stdout + checked.stderr).splitlines():
        if text.startswith("{") and "line" in (d := json.loads(text)):
            reported.setdefault((Path(d["file"]).name, d["line"]), d["message"])
    for key, case in where.items():
        ok = assignable(TYPES[case[0]], TYPES[case[1]])
        if ok and key in reported:
            failures.append(f"rejected: {show(case)}: {reported[key]}")
        elif not ok and key not in reported:
            failures.append(f"accepted: {show(case)}")
    failures += [f"{key[0]}:{key[1]}: {msg}" for key, msg in reported.items() if key not in where]
    if not reported:
        failures.append("nothing reported:\n" + (checked.stdout + checked.stderr)[:3000])
    print(f"[assignability] {len(where)} flows, {len(reported)} rejected")

    # Every accepted pair reaches the backend through every form.
    accepted = [p for p in pairs if assignable(TYPES[p[0]], TYPES[p[1]])]
    built = [(i, j, source, slot) for i, j in accepted for source in SOURCES for slot in SLOTS]
    src, _ = program(built)
    path = work / "accepted.py"
    path.write_text(src, encoding="utf-8")
    cmd = [args.natpy, str(path), "--no-gc", "-O0", "--out-dir", str(work / "out"), "-o", str(work / "accepted"),
           *linker.NATPY_FLAGS]
    if args.cxx:
        cmd += ["--cxx", args.cxx]
    if args.windows_toolchain:
        cmd += ["--windows-toolchain", args.windows_toolchain]
    compiled = run(cmd)
    if compiled.returncode != 0:
        failures.append("the accepted flows do not compile:\n" + (compiled.stdout + compiled.stderr)[:6000])
    print(f"[assignability] {len(built)} accepted flows compiled")

    if failures:
        print(f"FAIL: {len(failures)} assignability differences:")
        for f in failures[:80]:
            print("  - " + f)
        return 1
    print("PASS: assignability matrix")
    return 0


if __name__ == "__main__":
    sys.exit(main())
