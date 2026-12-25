# natpy-test: kind=case expect=run
# summary: homogeneous variable-length `tuple[T, ...]` -- construction from displays/tuple(),
#   indexing, slicing, len/in/count/index, ==/</hash against fixed-shape tuples, +, *, dict keys, borrowed parameters,
#   runtime-checked unpacking, iteration, container-literal elements, isinstance/type name, and
#   object-typed equality/hash of boxed values; every kind of slot (nested tuple, display, comprehension, ternary
#   branch, field, nullable, `object`) converts a fixed tuple.
from __future__ import annotations
from typing import Iterable, Sequence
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


class Trail:
    points: tuple[tuple[int, ...], int]
    held: tuple[int, ...]

    def __init__(self, wide: bool) -> None:
        self.points = ((1, 2) if wide else (), 7)
        self.held = (1, 2) if wide else ()


def nested(wide: bool) -> tuple[int, tuple[int, ...]]:
    return (1, (2, 3)) if wide else (4, ())


def maybe_pair(some: bool) -> tuple[int, int] | None:
    return (1, 2) if some else None


def as_floats(wide: bool) -> tuple[float, ...]:
    return (1, 2) if wide else (0.5,)


def widths(rows: Iterable[tuple[int, ...]]) -> int:
    n = 0
    for row in rows:
        n += len(row)
    return n


def test_every_slot_converts_a_fixed_tuple() -> None:
    assert nested(True) == (1, (2, 3)) and nested(False) == (4, ())
    assert Trail(True).points == ((1, 2), 7) and Trail(False).held == ()
    same_shape: dict[str, tuple[int, ...]] = {"a": (1, 2), "b": (3, 4)}
    assert same_shape["a"] == (1, 2) and same_shape == {"a": (1, 2), "b": (3, 4)}
    rows: list[tuple[int, ...]] = [(i, i) for i in range(2)]
    assert rows == [(0, 0), (1, 1)] and rows != [(0, 0), (1,)]
    by_key: dict[int, tuple[int, ...]] = {i: (i,) for i in range(3)}
    assert by_key[2] == (2,)
    deep: tuple[tuple[int, ...], ...] = ((1, 2), (3,), ())
    assert deep[1] == (3,) and len(deep[2]) == 0
    seqs: list[Sequence[int]] = [(1, 2), [3]]
    assert seqs[0][1] == 2 and seqs[1][0] == 3
    seen: set[tuple[int, ...]] = {(3,)}
    assert seen == {(3,)}
    built: tuple[tuple[int, ...], ...] = tuple([(i, i) for i in range(2)])
    assert built == ((0, 0), (1, 1))
    assert widths([(1, 2), (3,)]) == 3 and widths((i, i) for i in range(2)) == 4


def test_numbers_and_none_convert_on_the_way() -> None:
    assert as_floats(True)[1] == 2.0 and as_floats(False) == (0.5,)
    ints = (1, 2)
    floats: tuple[float, ...] = ints
    assert floats[0] / 2 == 0.5
    assert maybe_pair(False) is None
    held: tuple[int, ...] | None = maybe_pair(True)
    assert held is not None and len(held) == 2
    held = maybe_pair(False)
    assert held is None
    boxed: object | None = maybe_pair(False)
    assert boxed is None
    boxed = maybe_pair(True)
    assert boxed == (1, 2)


def test_branches_of_different_shapes_join() -> None:
    for wide in [True, False]:
        t = (1, 2) if wide else ()
        assert len(t) == (2 if wide else 0)
        n = 0
        for x in (1, 2) if wide else (5,):
            n += x
        assert n == (3 if wide else 5)
        u = (1, None) if wide else (2, 3)
        assert u[0] == (1 if wide else 2) and (u[1] is None) == wide


def merged(values: dict[str, tuple[int, int]], keys: dict[tuple[int, int], str]) -> int:
    by_name: dict[str, tuple[int, ...]] = {**values, "b": (1, 2, 3)}
    by_shape: dict[tuple[int, ...], str] = {**keys, (1,): "z"}
    assert by_shape[(3, 4)] == "q" and by_shape[(1,)] == "z"
    return total(by_name["a"]) + total(by_name["b"])


def test_unpacked_mappings_convert_their_entries() -> None:
    assert merged({"a": (1, 2)}, {(3, 4): "q"}) == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_basics, test_basics.__name__)
    registry.add_test_method(test_operators, test_operators.__name__)
    registry.add_test_method(test_containers_and_unpacking, test_containers_and_unpacking.__name__)
    registry.add_test_method(test_identity_and_object_equality, test_identity_and_object_equality.__name__)
    registry.add_test_method(test_fixed_tuples_into_borrowed_parameters,
                             test_fixed_tuples_into_borrowed_parameters.__name__)
    registry.add_test_method(test_every_slot_converts_a_fixed_tuple, test_every_slot_converts_a_fixed_tuple.__name__)
    registry.add_test_method(test_numbers_and_none_convert_on_the_way,
                             test_numbers_and_none_convert_on_the_way.__name__)
    registry.add_test_method(test_branches_of_different_shapes_join, test_branches_of_different_shapes_join.__name__)
    registry.add_test_method(test_unpacked_mappings_convert_their_entries, test_unpacked_mappings_convert_their_entries.__name__)
