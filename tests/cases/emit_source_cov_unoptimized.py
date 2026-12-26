# natpy-test: kind=native-only expect=run
# natpy-flags: -fno-refcount-opt -fno-noexcept-inference -fno-forward-decl-imports -fno-store-effect-pins
# summary: what each optimization otherwise writes another way: operands evaluated ahead of an expression that reads
#   them twice or not at all, loops over containers, callable fields, handles passed and returned
# exercises: 04-compiler-internals/refcount-elision.md, 04-compiler-internals/ownership-ir.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import ClassVar


class C:
    n: int
    f: Callable[[int], int]
    g: Callable[[int], int] | None
    kids: list[C]

    def __init__(self, n: int) -> None:
        self.n = n
        self.f = lambda k: k + 1
        self.g = lambda k: k + 2
        self.kids = []

    def calls(self) -> int:
        r = self.f(1)
        if self.g is not None:
            r += self.g(1)
        return r

    def me(self) -> C:
        return self


def eff(log: list[int], n: int) -> int:
    log.append(n)
    return n


def make(log: list[int], n: int) -> C:
    log.append(n)
    return C(n)


def gen(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def operands(log: list[int]) -> str:
    xs = [1, 2, 3]
    a = next((x for x in xs if x > 9), eff(log, 1))
    b = next((c for c in [C(1)] if c.n > 1), make(log, 2)).n
    c = [eff(log, 3), eff(log, 4)][eff(log, 0)] + eff(log, 5)
    d = max(eff(log, 6), eff(log, 7)) if eff(log, 8) in (8, 9) else 0
    e = isinstance(make(log, 9), (C, tuple)) and make(log, 10).me().n < eff(log, 11)
    f = f"{eff(log, 12)}{make(log, 13).n}"
    return f"{a} {b} {c} {d} {e} {f}"


def loops(d: dict[str, C], cs: list[C]) -> str:
    out: list[str] = []
    for k, v in d.items():
        out.append(k + str(v.n))
    for (i, c), j in zip(enumerate(cs), gen(5)):
        out.append(f"{i}{c.n}{j}")
    for i, c in enumerate(cs):
        c.kids.append(c)
        out.append(str(len(c.kids) + i))
    total = 0
    for i in range(len(cs)):
        total += cs[i].n
    last = cs[-1]
    cs[0] = last
    return " ".join(out) + f" {total} {cs[0] is last} {sum(x.n for x in cs)} {sorted([x.n for x in cs])}"


class Klass:
    LIM: ClassVar[int] = 3

    @classmethod
    def go(cls) -> int:
        f: Callable[[], int] = lambda: cls.LIM

        def g() -> int:
            return cls.LIM + 1
        return f() + g() + sum(cls.LIM for _ in range(2))


def __main__() -> int:
    assert Klass.go() == 13
    log: list[int] = []
    assert operands(log) == "1 2 8 7 True 1213"
    assert log == [1, 2, 3, 4, 0, 5, 8, 6, 7, 9, 10, 11, 12, 13]
    assert loops({"a": C(1)}, [C(2), C(3)]) == "a1 020 131 1 2 5 True 6 [3, 3]"
    assert C(1).calls() == 5
    return 0
