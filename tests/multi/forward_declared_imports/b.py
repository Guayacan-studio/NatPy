# Only holds and passes references to a's plain classes: `a.h` is forward-declared here, and `Holder`'s constructor and
# destructor are defined in b.cpp.
from __future__ import annotations
from a import X, Gadget, Z


class Holder:
    x: X
    maybe: X | None
    z: Z

    def __init__(self, x: X) -> None:
        self.x = x
        self.maybe = None
        self.z = Z(0)

    def get(self) -> X:
        return self.x

    def set_maybe(self, m: X | None) -> None:
        self.maybe = m

    def take(self, g: Gadget) -> int:
        return g.power()

    def total(self) -> int:
        t = self.x.bump()
        m = self.maybe
        if m is not None:
            t += m.bump()
        return t

    def make_z(self) -> Z:
        return self.z


class Counter:
    # No import-typed field: a plain class whose methods merely mention `X`.
    n: int

    def __init__(self) -> None:
        self.n = 0

    def feed(self, x: X | None) -> int:
        if x is not None:
            self.n += x.bump()
        return self.n


shared: X = X(100)


def make(v: int) -> Holder:
    return Holder(X(v))


def pick(h: Holder, other: X | None) -> X:
    if other is not None:
        return other
    return h.get()
