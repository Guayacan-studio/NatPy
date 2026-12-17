# natpy-test: kind=case expect=run
# summary: a @value_type whose fields include fixed tuples -- of numbers, of another @value_type, nested,
#   nullable, a single slot -- is an ordinary value: constructed, compared, hashed (a set and dict key),
#   printed, copied by dataclasses.replace, flattened by astuple, unpacked, passed as a `const T&` argument, stored in a
#   list and read back. A tuple of two or more slots is not a standard-layout C++ type, so such a struct
#   carries no standard-layout assertion (and cython.offsetof rejects it); nothing else about it changes.
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/dataclasses.md, 02-runtime-library/tuple.md

from __future__ import annotations

from dataclasses import astuple, dataclass, replace

from natpy import value_type
from test_registry import ITestRegistry


@dataclass(frozen=True)
@value_type
class V:
    a: float


@dataclass(frozen=True)
@value_type
class Cell:
    v: V
    hits: int
    pair: tuple[int, int]


@dataclass(frozen=True)
@value_type
class Segment:
    ends: tuple[V, V]
    tag: tuple[str, tuple[int, int]]
    single: tuple[float]
    span: tuple[int, int] | None


@dataclass
@value_type
class Cursor:  # not frozen: a tuple field reassigned in place
    at: tuple[int, int]
    steps: int


def advance(k: Cursor, dx: int, dy: int) -> Cursor:
    k.at = (k.at[0] + dx, k.at[1] + dy)
    k.steps += 1
    return k


def manhattan(c: Cell) -> int:
    x, y = c.pair
    return abs(x) + abs(y) + c.hits


def test_tuple_fields() -> None:
    c = Cell(V(1.0), 2, (3, 4))
    print(c)
    assert c.pair[1] == 4
    assert c == Cell(V(1.0), 2, (3, 4))
    assert c != Cell(V(1.0), 2, (4, 3))
    assert hash(c) == hash(Cell(V(1.0), 2, (3, 4)))
    seen = {c, Cell(V(1.0), 2, (3, 4)), Cell(V(2.0), 2, (3, 4))}
    assert len(seen) == 2
    by_cell = {c: "first"}
    assert by_cell[Cell(V(1.0), 2, (3, 4))] == "first"
    moved = replace(c, pair=(-5, 6))
    print(moved, astuple(Cursor((1, 2), 3)))
    assert manhattan(moved) == 13
    cells = [c, moved]
    assert cells[1].pair == (-5, 6)
    assert sum(manhattan(x) for x in cells) == 22


def test_nested_and_nullable_tuples() -> None:
    s = Segment((V(0.0), V(2.5)), ("road", (1, 2)), (0.5,), None)
    print(s)
    assert s.ends[1].a == 2.5
    name, (lo, hi) = s.tag
    assert name == "road" and lo + hi == 3
    assert s.single[0] == 0.5
    assert s.span is None
    t = replace(s, span=(7, 9))
    if t.span is not None:
        assert t.span[1] - t.span[0] == 2
    assert t != s and t == replace(s, span=(7, 9))
    assert hash(t) == hash(replace(s, span=(7, 9)))


def test_mutable_tuple_field() -> None:
    k = Cursor((0, 0), 0)
    k = advance(k, 2, 3)
    k.at = (k.at[0] - 1, k.at[1] + 1)
    k.steps += 1
    print(k)
    assert k.at == (1, 4) and k.steps == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_fields, test_tuple_fields.__name__)
    registry.add_test_method(test_nested_and_nullable_tuples, test_nested_and_nullable_tuples.__name__)
    registry.add_test_method(test_mutable_tuple_field, test_mutable_tuple_field.__name__)
