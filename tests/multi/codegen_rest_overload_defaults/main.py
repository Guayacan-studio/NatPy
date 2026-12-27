from __future__ import annotations
from lib import HasM, Impl, computed, fun, member, negated, once, seq, thing, Stubs


def use(h: HasM) -> int:
    return h.m(z=5)


def gen[T: HasM](h: T) -> int:
    return h.m(2)


def __main__() -> int:
    print(seq(1), seq("a"), seq(1, z=2), seq("a", z=2), seq("a", None))
    print(computed(1), computed("a"), computed(1, n=2), computed("a", n=2))
    print(member(1), member("a"), member(1, n=2), member("a", n=2))
    print(negated(1), negated("a"), negated(1, n=2), negated("a", n=2))
    print(thing(1), thing("a"), thing(1, n=2), thing("a", n=2))
    print(fun(1), fun("a"), fun(1, n=2), fun("a", n=2))
    print(once(1), once("a"), once(1, n=2), once("a", n=2))
    s: Stubs[int] = Stubs()
    print(s.m(1), s.m("a"), s.m(1, z=2), s.m("a", z=2), s.c(1), s.c("a"), s.c(1, z=2), s.c("a", z=2))
    print(use(Impl()), gen(Impl()))
    return 0
