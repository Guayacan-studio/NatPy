#!/usr/bin/env python3
"""Noexcept inference (S5.7) structural regression test.

Emits a small two-module project with `NATPY_DUMP_NOEXCEPT=1` and asserts, per function, the verdict the pass
reached (noexcept-inference.md) and whether `noexcept` is present in the emitted header declaration and source
definition:

  - every throw source keeps a function unmarked, and a function free of them is marked;
  - only non-overridable functions are marked (free functions, static and class methods, `__init__`, final-class,
    `@final`, value-type methods), while an overridable method's fact still serves an exact call;
  - getters are noexcept by default on any class, their overrides follow the root's slot, and
    `@__noexcept__(False)` lifts the contract;
  - a fact crosses a module boundary through the interface, and `-fno-noexcept-inference` keeps only the
    explicit marks and the getter contract;
  - an override of an explicit @__noexcept__ method is proven and marked;
  - a getter override that may raise under a noexcept slot is rejected.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import reset_workdir

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

PROJECT = {
    "nxb.py": '''from __future__ import annotations


def b_add(a: int, b: int) -> int:
    return a + b


def b_div(a: int, b: int) -> int:
    return a // b
''',
    "nxa.py": '''from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, final

from natpy import __noexcept__, value_type
from nxb import b_add, b_div


def pure(a: int, b: int) -> int:
    return a * b + (a - b) // 2


def div_by_var(a: int, b: int) -> int:
    return a // b


def float_div(a: float) -> float:
    return a / 2.0


def indexes(xs: list[int]) -> int:
    return xs[0]


def slices(xs: list[int]) -> list[int]:
    return xs[1:]


def asserts(x: int) -> int:
    assert x > 0
    return x


def raises() -> None:
    raise ValueError("x")


def recursive(n: int) -> int:
    if n <= 0:
        return 0
    return recursive(n - 1) + 1


def calls_pure(x: int) -> int:
    return pure(x, 1)


def calls_raises() -> None:
    raises()


def absorbs(xs: list[int]) -> int:
    try:
        return xs[3]
    except:
        return -1


def typed_handler(xs: list[int]) -> int:
    try:
        return xs[3]
    except IndexError:
        return -1


def exception_handler(xs: list[int]) -> int:
    try:
        return xs[3]
    except Exception:
        return -1


def cross_ok(x: int) -> int:
    return b_add(x, 1)


def cross_bad(x: int) -> int:
    return b_div(x, 0)


def membership(xs: list[int], d: dict[str, int], k: str) -> bool:
    return 3 in xs and k in d and len(xs) > 0


def loops(xs: list[str]) -> int:
    n = 0
    for s in xs:
        n += len(s)
    for i in range(10):
        n += i
    return n


def zero_step(a: int, b: int, step: int) -> int:
    # A zero step is an empty range, never a ValueError (control-flow.md), so the loop cannot throw.
    n = 0
    for i in range(a, b, step):
        n += i
    for j in range(a, b, 0):
        n += j
    return n


def appends(xs: list[int], s: str) -> int:
    xs.append(len(s))
    xs.clear()
    return len(xs)


def fstring(x: int, s: str) -> str:
    return f"{x}-{s}"


def fstring_spec(x: float) -> str:
    return f"{x:.2f}"


def gen(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def drains(n: int) -> int:
    total = 0
    for v in gen(n):
        total += v
    return total


def gen_raising(n: int) -> Iterator[int]:
    yield n // 0


def drains_raising() -> int:
    total = 0
    for v in gen_raising(1):
        total += v
    return total


def next_iter_list(xs: list[int]) -> int | None:
    return next(iter(xs), None)


def next_iter_set(xs: set[int]) -> int:
    return next(iter(xs), 0)


def next_list_direct(xs: list[str]) -> str | None:
    return next(xs, None)


def next_iter_str(s: str) -> str | None:
    return next(iter(s), None)


def next_iter_local(xs: list[int]) -> int:
    it = iter(xs)
    return next(it, 0)


def next_local_twice(xs: list[int]) -> int:
    it = iter(xs)
    a = next(it, 0)
    return a + next(it, 0)


def next_genexpr(xs: list[int]) -> int | None:
    return next((x * 2 for x in xs if x > 0), None)


def next_generator_call(n: int) -> int:
    return next(gen(n), -1)


def next_generator_local(n: int) -> int:
    g = gen(n)
    return next(g, -1)


def next_iter_generator_call(n: int) -> int | None:
    return next(iter(gen(n)), None)


def next_one_arg(xs: list[int]) -> int:
    return next(iter(xs))


def next_one_arg_local(xs: list[int]) -> int:
    it = iter(xs)
    return next(it)


class Counter(Iterator[int]):
    n: int

    def __init__(self) -> None:
        self.n = 0

    def __iter__(self) -> Iterator[int]:
        return self

    def __next__(self) -> bool:
        self.n += 1
        return self.n < 3

    def __value__(self) -> int:
        return self.n


def next_custom(c: Counter) -> int:
    return next(c, 0)


def next_custom_iter(c: Counter) -> int:
    return next(iter(c), 0)


def next_iterator_param(it: Iterator[int]) -> int:
    return next(it, 0)


def next_rebound_local(xs: list[int], ys: list[int]) -> int:
    it = iter(xs)
    it = iter(ys)
    return next(it, 0)


def next_local_from_param(it0: Iterator[int]) -> int:
    it = it0
    return next(it, 0)


def next_local_custom(c: Counter) -> int:
    it = iter(c)
    return next(it, 0)


def next_raising_generator() -> int:
    return next(gen_raising(1), 0)


def next_raising_generator_local() -> int:
    g = gen_raising(1)
    return next(g, 0)


def maybe_raises(xs: list[int]) -> list[int]:
    return [1 // len(xs)]


def next_default_raises(xs: list[int], ys: list[int]) -> int:
    return next(iter(xs), ys[0])


def next_source_raises(xs: list[int]) -> int:
    return next(iter(maybe_raises(xs)), 0)


def next_source_raises_direct(xs: list[int]) -> int:
    return next(maybe_raises(xs), 0)


def next_dict_values(d: dict[str, int]) -> int | None:
    return next(iter(d.values()), None)


def calls_next_idiom(xs: list[int]) -> int:
    first = next_iter_list(xs)
    return 0 if first is None else first


class OpenKey:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@final
class HashedKey:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __hash__(self) -> int:
        return 1 // self.n

    def __eq__(self, other: object) -> bool:
        return True


def set_add_int(s: set[int], x: int) -> int:
    s.add(x)
    return len(s)


def set_discard_str(s: set[str], x: str) -> int:
    s.discard(x)
    return len(s)


def set_add_float(s: set[float], x: float) -> int:
    s.add(x)
    return len(s)


def set_add_pair(s: set[tuple[int, str]], x: int) -> int:
    s.add((x, "a"))
    return len(s)


def dict_get_default(d: dict[str, int], k: str) -> int:
    return d.get(k, 0)


def dict_get_optional(d: dict[str, int], k: str) -> int | None:
    return d.get(k)


def dict_pop_default(d: dict[str, int], k: str) -> int | None:
    return d.pop(k, None)


def dict_setdefault_int(d: dict[int, int], k: int) -> int:
    return d.setdefault(k, 0)


def dict_pop_required(d: dict[str, int], k: str) -> int:
    return d.pop(k)


def dict_del(d: dict[str, int], k: str) -> int:
    del d[k]
    return len(d)


def set_remove(s: set[int], x: int) -> int:
    s.remove(x)
    return len(s)


def set_add_open_key(s: set[OpenKey], x: OpenKey) -> int:
    s.add(x)
    return len(s)


def set_add_hashed_key(s: set[HashedKey], x: HashedKey) -> int:
    s.add(x)
    return len(s)


def dict_get_open_key(d: dict[OpenKey, int], k: OpenKey) -> int:
    return d.get(k, 0)


def dict_get_hashed_key(d: dict[HashedKey, int], k: HashedKey) -> int:
    return d.get(k, 0)


def dict_pop_open_key(d: dict[OpenKey, int], k: OpenKey) -> int | None:
    return d.pop(k, None)


def dict_get_default_raises(d: dict[str, int], k: str, xs: list[int]) -> int:
    return d.get(k, xs[0])


@__noexcept__(False)
def opted_out(x: int) -> int:
    return x


class Shape:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side

    @property
    def size(self) -> int:
        return self.side

    @property
    @__noexcept__(False)
    def label(self) -> str:
        return "shape"

    @staticmethod
    def unit() -> int:
        return 1

    @classmethod
    def twice(cls, x: int) -> int:
        return x * 2


class Sub(Shape):
    @property
    def size(self) -> int:
        return self.side + 1

    @property
    def label(self) -> str:
        raise ValueError("no label")


@final
class Sealed(Shape):
    def area(self) -> int:
        return super().area() + 1

    def virtual_call(self, s: Shape) -> int:
        return s.area()

    def getter_call(self, s: Shape) -> int:
        return s.size


def via_virtual(s: Shape) -> int:
    return s.area()


def via_getter(s: Shape) -> int:
    return s.size


def via_sealed(s: Sealed) -> int:
    return s.area()


@value_type
class Point:
    x: int
    y: int

    def total(self) -> int:
        return self.x + self.y


@dataclass
class Config:
    name: str = "cfg"
    level: int = 0


def makes_config() -> int:
    return Config().level


class Explicit:
    @__noexcept__
    def ping(self) -> int:
        return 1


class ExplicitSub(Explicit):
    def ping(self) -> int:
        return 2


class Zbase:
    @__noexcept__
    def level(self) -> int:
        return 1


class Ymid(Zbase):
    def level(self) -> int:
        return 2


class Xleaf(Ymid):
    def level(self) -> int:
        return 3


def via_mid(y: Ymid) -> int:
    return y.level()
''',
}

BAD_GETTER = '''from __future__ import annotations


class Base:
    @property
    def value(self) -> int:
        return 1


class Derived(Base):
    @property
    def value(self) -> int:
        return 1 // 0
'''


def parse_dump(stderr: str) -> dict[str, tuple[bool, bool, str]]:
    out: dict[str, tuple[bool, bool, str]] = {}
    for m in re.finditer(r"^noexcept: (\S+) nothrow=(\d) emitted=(\d) reason=(.*)$", stderr, re.M):
        out[m.group(1)] = (m.group(2) == "1", m.group(3) == "1", m.group(4))
    return out


def declares_noexcept(text: str, name: str, definition: bool = False) -> bool | None:
    """Whether the first declaration (or, with `definition`, the first out-of-line definition) of `name`
    carries `noexcept`; None when absent."""
    tail = r"[^;{\n]*\{" if definition else r"[^;{\n]*"
    m = re.search(rf"^[^\n;]*\b{re.escape(name)}\(([^()]|\([^()]*\))*\){tail}", text, re.M)
    if m is None:
        return None
    return "noexcept" in m.group(0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    work = reset_workdir(Path(args.workdir))
    src, out = work / "src", work / "out"
    src.mkdir(parents=True, exist_ok=True)
    for name, text in PROJECT.items():
        (src / name).write_text(text, encoding="utf-8")

    def run(source: Path, main_mod: str, extra: list[str], tag: str) -> subprocess.CompletedProcess[str]:
        cmd = [args.natpy, str(source), "--main", main_mod, "-c", "--out-dir", str(out / tag),
               "--cache-dir", str(work / f"cache-{tag}"), "--no-incremental"] + extra
        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        print(f"[noexcept_inference:{tag}] running:", " ".join(cmd))
        env = dict(os.environ, NATPY_DUMP_NOEXCEPT="1")
        return subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")

    on = run(src, "nxa", [], "on")
    off = run(src, "nxa", ["-fno-noexcept-inference"], "off")
    for p, tag in ((on, "on"), (off, "off")):
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit the project ({tag})")
            print(p.stderr[-4000:])
            sys.exit(1)

    verdicts = parse_dump(on.stderr)
    hdr_on = (out / "on" / "nxa" / "__init__.h").read_text(encoding="utf-8")
    cpp_on = (out / "on" / "nxa" / "__init__.cpp").read_text(encoding="utf-8")
    hdr_off = (out / "off" / "nxa" / "__init__.h").read_text(encoding="utf-8")
    failures: list[str] = []

    def want(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    def verdict(qname: str, nothrow: bool, emitted: bool, reason: str | None = None) -> None:
        got = verdicts.get("nxa::" + qname)
        if got is None:
            failures.append(f"{qname}: no verdict dumped")
            return
        want(got[0] == nothrow and got[1] == emitted,
             f"{qname}: expected nothrow={nothrow} emitted={emitted}, got nothrow={got[0]} emitted={got[1]} "
             f"(reason {got[2]!r})")
        if reason is not None:
            want(got[2].startswith(reason), f"{qname}: expected reason {reason!r}, got {got[2]!r}")

    # Throw sources and the functions free of them.
    verdict("pure", True, True)
    verdict("div_by_var", False, False, "zero-division")
    verdict("float_div", True, True)
    verdict("indexes", False, False, "subscript")
    verdict("slices", True, True)
    verdict("asserts", False, False, "assert")
    verdict("raises", False, False, "raise")
    verdict("recursive", True, True)
    verdict("calls_pure", True, True)
    verdict("calls_raises", False, False, "dep:nxa::raises")
    verdict("absorbs", True, True)
    verdict("typed_handler", False, False)
    verdict("exception_handler", True, True)
    verdict("cross_ok", True, True)
    verdict("cross_bad", False, False, "dep:nxb::b_div")
    verdict("membership", True, True)
    verdict("loops", True, True)
    verdict("zero_step", True, True)
    verdict("appends", True, True)  # the stdlib's audited @__noexcept__ glue, read from the bundle
    verdict("fstring", True, True)
    verdict("fstring_spec", False, False, "fstring-spec")
    verdict("drains", True, True)
    verdict("drains_raising", False, False, "dep:nxa::gen_raising")
    verdict("gen", True, True)
    verdict("opted_out", True, False)
    # next(x, default) cannot raise StopIteration: nothrow exactly when advancing `x` follows the iteration rule.
    for name in ("next_iter_list", "next_iter_set", "next_list_direct", "next_iter_str", "next_iter_local",
                 "next_local_twice", "next_genexpr", "next_generator_call", "next_generator_local",
                 "next_iter_generator_call", "calls_next_idiom"):
        verdict(name, True, True)
    verdict("next_one_arg", False, False, "next")
    verdict("next_one_arg_local", False, False, "next")
    verdict("next_custom", False, False, "next")
    verdict("next_custom_iter", False, False)
    verdict("next_iterator_param", False, False, "next")
    verdict("next_rebound_local", False, False, "next")
    verdict("next_local_from_param", False, False, "next")
    verdict("next_local_custom", False, False)
    verdict("next_raising_generator", False, False, "dep:nxa::gen_raising")
    verdict("next_raising_generator_local", False, False, "dep:nxa::gen_raising")
    verdict("next_default_raises", False, False, "subscript")
    verdict("next_source_raises", False, False)
    verdict("next_source_raises_direct", False, False)
    verdict("next_dict_values", False, False)  # a view is a generator-backed iterator the iteration rule rejects
    # set/dict methods that only hash and compare the key follow the `in` test and dict store rule.
    for name in ("set_add_int", "set_discard_str", "set_add_float", "set_add_pair", "dict_get_default",
                 "dict_get_optional", "dict_pop_default", "dict_setdefault_int"):
        verdict(name, True, True)
    verdict("dict_pop_required", False, False, "dep:builtins::dict._natpy_pop_required")
    verdict("dict_del", False, False, "subscript-dunder")
    verdict("set_remove", False, False, "dep:builtins::set.remove")
    for name in ("set_add_open_key", "set_add_hashed_key", "dict_get_open_key", "dict_get_hashed_key",
                 "dict_pop_open_key"):
        verdict(name, False, False)
    verdict("dict_get_default_raises", False, False, "subscript")
    # Dispatch and eligibility.
    verdict("Shape.__init__", True, True)
    verdict("Shape.area", True, False)
    verdict("Shape.unit", True, True)
    verdict("Shape.twice", True, True)
    verdict("Sealed.area", True, True)
    verdict("Sealed.virtual_call", False, False, "dep:nxa::Shape.area")
    verdict("via_virtual", False, False)
    verdict("via_sealed", True, True)
    verdict("Point.total", True, True)
    verdict("makes_config", True, True)
    # The getter contract.
    verdict("Shape.__natpy_get_size", True, True)
    verdict("Sub.__natpy_get_size", True, True)
    verdict("Sealed.getter_call", True, True)
    verdict("via_getter", True, True)
    verdict("Shape.__natpy_get_label", True, False)
    # An override of an explicit @__noexcept__ slot is proven and marked, even without inference.
    verdict("ExplicitSub.ping", True, True)
    # A chain decided in reverse name order: the leaf sees its parent as a noexcept slot all the same, and a call
    # through the middle class cannot throw.
    verdict("Xleaf.level", True, True)
    verdict("Ymid.level", True, True)
    verdict("via_mid", True, True)
    verdict("Sub.__natpy_get_label", False, False)

    # Header declaration and source definition agree.
    for name, marked in (("pure", True), ("div_by_var", False), ("recursive", True), ("unit", True),
                         ("__natpy_get_size", True), ("__natpy_get_label", False), ("total", True)):
        want(declares_noexcept(hdr_on, name) == marked, f"{name}: header noexcept should be {marked}")
    want(declares_noexcept(cpp_on, "pure", True) is True, "pure: the .cpp definition must carry noexcept too")
    want(declares_noexcept(cpp_on, "div_by_var", True) is False, "div_by_var: the .cpp definition must not")
    want(re.search(r"virtual int64_t area\(\)(?! noexcept)", hdr_on) is not None,
         "Shape.area: an overridable method is never marked")
    # -fno-noexcept-inference keeps only the getter contract.
    want(declares_noexcept(hdr_off, "pure") is False, "-fno-noexcept-inference: pure must not be marked")
    want(declares_noexcept(hdr_off, "__natpy_get_size") is True,
         "-fno-noexcept-inference: the getter contract stays on")
    want(re.search(r"int64_t ping\(\) noexcept override", hdr_off) is not None,
         "-fno-noexcept-inference: an override of a @__noexcept__ slot stays noexcept")

    # A raising override of a noexcept getter is rejected.
    bad = work / "bad"
    bad.mkdir(exist_ok=True)
    (bad / "nxbad.py").write_text(BAD_GETTER, encoding="utf-8")
    rejected = run(bad / "nxbad.py", "nxbad", [], "bad")
    want(rejected.returncode != 0 and "overrides a noexcept getter" in rejected.stderr,
         f"a raising getter override must be rejected; got rc={rejected.returncode}: {rejected.stderr[-1500:]}")

    if failures:
        print("FAIL: noexcept inference")
        for f in failures:
            print("  - " + f)
        sys.exit(1)
    print("PASS: noexcept inference")


if __name__ == "__main__":
    main()
