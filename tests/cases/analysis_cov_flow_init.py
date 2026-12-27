# natpy-test: kind=case expect=run
# summary: fields that `__init__` does assign before anything reads them: by a list target, by a `for` over a field, through
#   a property that stores into its one field or into another object, by a method it calls that reads them back; and what
#   reads no field yet: a closure a method makes, a handler that nothing reaches, an `__init__` that always raises
# exercises: 01-type-system/classes-inheritance.md §4a
from __future__ import annotations

from collections.abc import Callable

from test_registry import ITestRegistry


class P:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class ListTarget:
    a: P
    b: P
    c: list[P]
    d: P

    def __init__(self, p: P, q: P) -> None:
        [self.a, self.b] = p, q
        self.d, *self.c = p, q, q


class LoopTarget:
    last: P
    total: int

    def __init__(self, ps: list[P]) -> None:
        self.total = 0
        for self.last in ps:
            self.total += self.last.n
        self.last = P(self.total)


class ThroughProperty:
    _a: P
    k: int

    def __init__(self, n: int) -> None:
        self.a = P(n)
        self.k = self.a.n

    @property
    def a(self) -> P:
        return self._a

    @a.setter
    def a(self, v: P) -> None:
        self._a = v


class IntoAnother:
    inner: LoopTarget
    c: P

    def __init__(self, n: int) -> None:
        self.inner = LoopTarget([])
        self.a = P(n)
        self.c = self.a

    @property
    def a(self) -> P:
        return self.inner.last

    @a.setter
    def a(self, v: P) -> None:
        self.inner.last = v


class Closures:
    a: P
    read: Callable[[], int]
    write: Callable[[], None]

    def __init__(self, n: int) -> None:
        self.read = self.reader()
        self.write = self.writer()
        self.a = P(n)

    def reader(self) -> Callable[[], int]:
        def g() -> int:
            return self.a.n

        h = lambda: self.a.n + g()
        return h

    def writer(self) -> Callable[[], None]:
        def g() -> None:
            self.a = P(self.a.n + 1)

        return g


class StoredByCaller:
    a: P
    k: int

    def __init__(self) -> None:
        self.k = self.first()
        self.a = P(6)

    def first(self) -> int:
        self.a = P(5)
        return self.second()

    def second(self) -> int:
        return self.a.n


class QuietHandler:
    a: P

    def __init__(self, p: P) -> None:
        try:
            pass
        except ValueError:
            raise RuntimeError(str(self.a.n))
        self.a = p


class NeverMade:
    a: P

    def __init__(self) -> None:
        raise ValueError("no")


class Counts:
    a: P
    distinct: int
    total: int

    def __init__(self, xs: list[int]) -> None:
        try:
            self.distinct = len({x % 3 for x in xs})
            self.total = sum(x * 2 for x in xs)
        except ValueError:
            self.total = 0
        self.a = P(self.total)


# A static `__init__` has no instance to assign to.
class StaticInit:
    a: P
    b: int = 3

    @staticmethod
    def __init__(p: P) -> None:
        p.n += 1


def pair() -> tuple[P, P]:
    return P(5), P(6)


class IdleHandlers:
    """The bodies cannot raise, so nothing comes through the handlers, which say nothing of what is assigned."""
    a: P
    n: int

    def __init__(self, n: int) -> None:
        self.a = P(1)
        self.n = 1
        x = P(2)
        try:
            m = n
        except ValueError:
            x, y = pair()
            self.a = x
        finally:
            self.n += self.a.n
        try:
            m = n
        except ValueError:
            self.n = 0
        self.n += self.a.n


def test_initialized_fields() -> None:
    t = ListTarget(P(1), P(2))
    assert (t.a.n, t.b.n, t.d.n, [x.n for x in t.c]) == (1, 2, 1, [2, 2])
    assert LoopTarget([P(1), P(2)]).last.n == 3
    assert ThroughProperty(4).k == 4
    assert IntoAnother(5).c.n == 5
    c = Closures(6)
    c.write()
    assert c.read() == 14
    s = StoredByCaller()
    assert s.k == 5 and s.a.n == 6
    assert QuietHandler(P(8)).a.n == 8
    made = Counts([1, 2, 4])
    assert (made.distinct, made.a.n) == (2, 14)
    try:
        NeverMade()
        assert False
    except ValueError as e:
        assert str(e) == "no"
    assert IdleHandlers(4).n == 3
    p = P(1)
    assert StaticInit(p).b == 3 and p.n == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_initialized_fields, test_initialized_fields.__name__)
