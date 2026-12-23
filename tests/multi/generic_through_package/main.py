from __future__ import annotations
import lib
import lib as lx
from lib import Store as S2


class Mine(lib.Named):
    pass


class Sub(lib.Store[str, int]):
    pass


class Gen[T](lib.Store[str, T]):
    extra: lib.Store[int, T] | None = None


class Holder:
    s: lib.Store[str, float]
    m: dict[str, lib.Store[str, int]]

    def __init__(self) -> None:
        self.s = lib.Store()
        self.m = {"a": lib.Store()}


G: lib.Store[str, int] = lib.Store()


def use(s: lib.Store[str, float]) -> int:
    return s.put("b", 2.5)


def mk[T](v: T) -> lib.Store[str, T]:
    s: lib.Store[str, T] = lx.Store()
    s.put("k", v)
    return s


def rows(r: lib.Rows[int]) -> int:
    return r[0].b


def __main__() -> int:
    m: lib.Store[str, float] = lib.Store()
    print(m.put("a", 1.5), use(m))
    e = lib.Store[str, int]()
    print(e.put("x", 3), lib.first([4, 5]), lib.first(["q"]))
    f = lib.Shop[str, int]()
    print(f.put("x", 3))
    s = Sub()
    s.put("z", 1)
    g: Gen[str] = Gen()
    g.extra = lib.Store()
    print(s.data, g.put("a", "b"), g.extra.put(1, "x"))
    rr: lib.Rows[str] = [lib.Pair("a", "b")]
    mm: lib.May[int] = None
    tb: lib.Tab[int] = {"a": [(1, "x")]}
    al: lib.Al = {"q": lib.Pair(1, "z")}
    q: lib.Named = Mine()

    def inner(r: lib.Rows[int], st: lib.Store[str, int]) -> lib.Rows[int]:
        return r + [lib.Pair("i", st.put("p", 1))]

    print(rr[0].b, mm, tb["a"][0][0] + 1, al["q"].b, q.name, len(inner([], lib.Store())))
    h = Holder()
    print(h.s.put("a", 1.0), h.m["a"].put("b", 2), G.put("g", 1), mk(3).data)
    print(lib.Store.of(3), lib.Node(Mine()).v.name, lib.Node[Mine](Mine()).v.name)
    p = lib.Pair(1, "x")
    print(p.a + 1, p.b.upper(), rows([lib.Pair("a", 7)]))
    try:
        raise lib.Err[int]("boom")
    except lib.Err as err:
        print(err)
    z: S2[str, int] = lib.Store()
    print(z.put("a", 1), [lib.Pair(i, i) for i in range(2)][1].a)
    return 0
