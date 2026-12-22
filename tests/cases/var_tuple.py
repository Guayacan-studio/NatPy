# natpy-test: kind=case expect=run
# summary: homogeneous variable-length `tuple[T, ...]` -- construction from displays/tuple(),
#   indexing, slicing, len/in/count/index, ==/</hash against fixed-shape tuples, +, *, dict keys, borrowed parameters,
#   runtime-checked unpacking, iteration, container-literal elements, isinstance/type name, and
#   object-typed equality/hash of boxed values.
from __future__ import annotations
from typing import Sequence
from test_registry import ITestRegistry


def total(xs: tuple[int, ...]) -> int:
    s: int = 0
    for x in xs:
        s += x
    return s


def names() -> tuple[str, ...]:
    return ("a", "b", "c")


def unpack3(xs: tuple[int, ...]) -> str:
    try:
        a, b, c = xs
        return str(a + b + c)
    except ValueError as e:
        return str(e)


def test_basics() -> None:
    t: tuple[int, ...] = (1, 2, 3)
    assert repr(t) == "(1, 2, 3)" and len(t) == 3 and t[0] == 1 and t[-1] == 3
    assert t[1:] == (2, 3) and t[::-1] == (3, 2, 1)
    assert total(t) == 6 and total((4, 5)) == 9 and total(()) == 0
    e: tuple[int, ...] = ()
    one: tuple[str, ...] = ("x",)
    assert repr(e) == "()" and repr(one) == "('x',)" and not e and bool(t)
    assert 2 in t and 9 not in t and t.count(2) == 1 and t.index(3) == 2
    assert names() == ("a", "b", "c") and str(names()) == "('a', 'b', 'c')"


def test_operators() -> None:
    t: tuple[int, ...] = (1, 2, 3)
    assert t == (1, 2, 3) and (1, 2, 3) == t and t != (1, 2)
    assert t + (4,) == (1, 2, 3, 4) and t * 2 == (1, 2, 3, 1, 2, 3)
    assert t < (1, 2, 4) and t > (1, 2) and t <= (1, 2, 3) and t >= (0,)
    u: tuple[int, ...] = tuple([7, 8])
    assert u == (7, 8) and hash(t) == hash((1, 2, 3)) and hash(u) == hash(tuple([7, 8]))
    assert list(u) == [7, 8] and sorted(t, reverse=True) == [3, 2, 1] and max(t) == 3


def test_containers_and_unpacking() -> None:
    t: tuple[int, ...] = (1, 2, 3)
    d: dict[tuple[int, ...], str] = {}
    d[t] = "k"
    assert d[(1, 2, 3)] == "k" and d[tuple([1, 2, 3])] == "k"
    nested: list[tuple[str, ...]] = [("a",), ("b", "c")]
    assert str(nested) == "[('a',), ('b', 'c')]"
    a, b, c = names()
    assert a + b + c == "abc"
    assert unpack3((1, 2, 3)) == "6"
    assert unpack3((1, 2)) == "not enough values to unpack (expected 3, got 2)"
    assert unpack3((1, 2, 3, 4)) == "too many values to unpack (expected 3, got 4)"


def test_identity_and_object_equality() -> None:
    t: tuple[int, ...] = (1, 2)
    o: object = t
    f: object = (1, "a")
    n: object = 5
    assert type(t).__name__ == "tuple" and isinstance(o, tuple) and isinstance(f, tuple) and not isinstance(n, tuple)
    a: object = 1
    b: object = 1
    c: object = 1.0
    s1: object = "x"
    s2: object = "x"
    assert a == b and a == c and s1 == s2 and hash(a) == hash(c)
    objs: tuple[object, ...] = (1, "x")
    assert objs == (1, "x") and objs.count("x") == 1
    maybe: str | None = "q"
    assert str(maybe) == "q" and f"{maybe}" == "q"


def count_all(xs: tuple[int, ...], names: Sequence[str] | None = None) -> int:
    return len(xs) + (0 if names is None else len(names))


class Tally:
    @staticmethod
    def of(xs: Sequence[int]) -> int:
        return len(xs)


def test_fixed_tuples_into_borrowed_parameters() -> None:
    pair = (1, 2)
    assert count_all((1,)) == 1 and count_all(pair) == 2 and count_all(()) == 0
    assert count_all(xs=(1, 2, 3), names=("a", "b")) == 5
    assert Tally.of((4, 5)) == 2 and Tally.of(pair) == 2 and Tally.of(range(3)) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_basics, test_basics.__name__)
    registry.add_test_method(test_operators, test_operators.__name__)
    registry.add_test_method(test_containers_and_unpacking, test_containers_and_unpacking.__name__)
    registry.add_test_method(test_identity_and_object_equality, test_identity_and_object_equality.__name__)
    registry.add_test_method(test_fixed_tuples_into_borrowed_parameters,
                             test_fixed_tuples_into_borrowed_parameters.__name__)
