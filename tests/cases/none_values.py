# natpy-test: kind=case expect=run
# summary: a value whose only type is None is an ordinary None: a local assigned only None, the value of a
#   call to a `-> None` function (which still runs first) read into a local, an argument, a display, an
#   `object | None` return, an `or` chain of Nones; a `-> None` call stays a plain statement, a `return`
#   from a `-> None` function and a lambda's body. Into a nullable slot -- `int | None`, `str | None`,
#   `object | None` -- the value (a call, a name bound to one, a ternary branch) runs and is that slot's None: an
#   annotated local, a rebinding, an argument, a return, a dict entry, a field, a generic receiver's `T`
#   (`list[int | None].append`, a method of `Box[int | None]`), a tuple slot, a generic function's `T`. A `-> None` property getter's
#   value is None too, and a `-> None` override of a method or getter returning `T | None` returns None through it.
# exercises: 01-type-system/nullability.md, 03-semantics/functions-and-calls.md

from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry

LOG: list[str] = []


def note(s: str) -> None:
    LOG.append(s)


def relay(s: str) -> None:
    return note(s)


def as_object(s: str) -> object | None:
    return note(s)


def test_none_values() -> None:
    nothing = None
    print(nothing, nothing is None)
    y = note("a")
    print(y)
    print(note("b"), [note("c"), None])
    assert as_object("d") is None
    relay("e")
    cb: Callable[[], None] = lambda: note("f")
    cb()
    both = None or None
    print(both)
    either = note("g") or None
    print(either)
    print(LOG)


def maybe_int(c: bool) -> int | None:
    return note("x") if c else 3


def take(x: int | None) -> int:
    return -1 if x is None else x


class Slot:
    v: str | None

    def __init__(self) -> None:
        self.v = "set"


class _Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def put(self, v: T) -> None:
        self.v = v


def _ident[T](x: T) -> T:
    return x


def test_none_values_into_generic_slots() -> None:
    LOG.clear()
    xs: list[int | None] = []
    xs.append(note("a"))
    b: _Box[int | None] = _Box[int | None](3)
    b.put(note("b"))
    t: tuple[int | None, str] = (note("c"), "c")
    w: list[tuple[int | None, str]] = [(note("d"), "d")]
    print(xs, b.v, t, w, _ident(note("e")))
    print(LOG)


def test_none_values_into_nullable_slots() -> None:
    LOG.clear()
    print(maybe_int(True), maybe_int(False))
    r = note("b")
    x: int | None = note("f")
    print(x)
    x = 4
    x = note("g")
    print(x, take(note("h")), take(r))
    y: int | None = r
    print(y)
    d: dict[str, int | None] = {}
    d["a"] = note("i")
    print(d)
    s = Slot()
    s.v = note("j")
    print(s.v)
    z: str | None = note("k") if len(LOG) > 100 else "k"
    print(z)
    print(LOG)


class Source:
    @property
    def empty(self) -> None:
        note("empty")

    @property
    def maybe(self) -> int | None:
        return 1

    def find(self, k: int = 2) -> str | None:
        return str(k)


class Hollow(Source):
    @property
    def maybe(self) -> None:
        note("maybe")

    def find(self, k: int = 2) -> None:
        note("find" + str(k))


class Hollower(Hollow):
    @property
    def maybe(self) -> None:
        super().maybe
        note("deeper")

    def find(self, k: int = 2) -> None:
        super().find(k + 1)


def read_empty(s: Source) -> int | None:
    return s.empty


def test_none_getters() -> None:
    LOG.clear()
    s = Source()
    s.empty
    x: int | None = s.empty
    y = s.empty or 3
    print(s.empty, f"{s.empty}", [s.empty], s.empty is None, x, y, read_empty(s))
    print(type(s).empty is None)
    print(LOG)


def test_none_overrides_of_nullable_results() -> None:
    LOG.clear()
    for s in [Source(), Hollow(), Hollower()]:
        print(s.maybe, s.find(), s.find(7))
    h: Hollow = Hollower()
    f = h.find
    f(1)
    print(h.maybe, h.find())
    print(LOG)


none_arm__ran: list[int] = []


def none_arm__note() -> None:
    none_arm__ran.append(1)


def none_arm__inc(n: int) -> int:
    return n + 1


def test_none_call_in_a_callable_conditional_runs() -> None:
    none_arm__ran.clear()
    for use in [True, False]:
        f: Callable[[int], int] | None = none_arm__inc if use else none_arm__note()
        g: Callable[[int], int] | None = None if use else none_arm__inc
        assert (f is not None) == use and (g is None) == use
    assert len(none_arm__ran) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_values, test_none_values.__name__)
    registry.add_test_method(test_none_values_into_nullable_slots, test_none_values_into_nullable_slots.__name__)
    registry.add_test_method(test_none_values_into_generic_slots, test_none_values_into_generic_slots.__name__)
    registry.add_test_method(test_none_getters, test_none_getters.__name__)
    registry.add_test_method(test_none_overrides_of_nullable_results, test_none_overrides_of_nullable_results.__name__)
    registry.add_test_method(test_none_call_in_a_callable_conditional_runs,
                             test_none_call_in_a_callable_conditional_runs.__name__)
