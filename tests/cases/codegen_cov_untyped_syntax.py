# natpy-test: kind=case expect=run
# summary: ordinary programs whose syntax holds nodes without a type or a list with holes in it -- annotations of a
#   loop's locals, `**` in a dict display, `global` in a method that `__init__` calls, a nested def without `->`, the arm
#   of a conditional that is never evaluated, bare function names, `super()`, static methods named like a container's --
#   and comparisons, forward references and copies whose C++ depends on more than the operand at hand
# exercises: 04-compiler-internals/refcount-elision.md, 04-compiler-internals/noexcept-inference.md §6,
#   03-semantics/control-flow.md §5, 01-type-system/unions.md
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from natpy import value_type
from test_registry import ITestRegistry


# ---- loops ----------------------------------------------------------------


def firsts(rows: list[list[int]]) -> int:
    t = 0
    for i in range(len(rows)):
        row: list[int] = rows[i]
        t += row[0]
    return t


def chained(xs: list[int]) -> list[int]:
    a = b = 0
    out: list[int] = []
    for x in xs:
        a = b = x + b
        out.append(x + a + b)
    return out


def grown(rows: list[list[int]], xs: list[int]) -> None:
    for row in rows:
        for x in xs:
            row.append(x)


def spread_rows(pairs: list[tuple[list[int], int]], xs: list[int]) -> None:
    for row, n in pairs:
        for x in xs:
            row.append(x * n)


class Item:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def last_unread(items: list[Item]) -> str:
    last = items[0]
    names = ""
    for it in items:
        names += it.name
        last = it
    return names


def merged(base: dict[str, int]) -> int:
    t = 0
    for i in range(3):
        d = {**base, "i": i}
        t += len(d) + d["i"]
    return t


def double(n: int) -> int:
    return n * 2


def negate(n: int) -> int:
    return -n


def functions_in_a_loop(xs: list[int]) -> list[int]:
    out: list[int] = []
    for i in range(len(xs)):
        f = double
        g = negate if xs[i] % 2 else double
        out.append(f(xs[i]) + g(xs[i]))
    return out


def quotients(xs: list[int], by: list[int]) -> int:
    t = 0
    for i in range(len(xs)):
        q, r = divmod(xs[i], by[i])
        t += q * 10 + r + divmod(xs[i], 2)[1]
    return t


class Gauge:
    _level: int

    def __init__(self) -> None:
        self._level = 0

    @property
    def level(self) -> int:
        return self._level

    @level.setter
    def level(self, n: int) -> None:
        self._level = n


class Clamped(Gauge):
    seen: list[int]

    def __init__(self) -> None:
        super().__init__()
        self.seen = []

    def feed(self, xs: list[int]) -> int:
        for i in range(len(xs)):
            self.level = min(xs[i], 9)
            self.seen.append(super().level)
        return self.level


# ---- names of containers' methods ------------------------------------------


class Table:
    @staticmethod
    def sort() -> int:
        return 1

    @staticmethod
    def items(n: int) -> list[int]:
        return [n, n + 1]

    @staticmethod
    def keys() -> list[int]:
        return [7]


class SortedTable(Table):
    def run(self, xs: list[int]) -> int:
        t = 0
        for i in range(len(xs)):
            t += xs[i] + super().sort()
        return t


def values(n: int) -> list[int]:
    return [n * 3]


calls: list[str] = []


def noted(s: str) -> int:
    calls.append(s)
    return len(calls)


def container_names() -> list[int]:
    first = noted("a") + sum([noted("b") + x for x in Table.items(3)]) + noted("c")
    second = noted("d") * 100 + sum([noted("e") + x for x in values(2)]) + sum([x for x in Table.keys()])
    return [Table.sort(), first, second]


# ---- syntax the checker gives no type --------------------------------------


counter: int = 0


class Counted:
    name: str

    def __init__(self) -> None:
        self.bump()
        self.name = "a"

    def bump(self) -> None:
        global counter
        counter += 1


def size(v: int | str) -> int:
    return (v if isinstance(v, int) else len(v)) + 1


def shown(v: int | str) -> str:
    out: list[str] = []
    out.append(f"int {v}") if isinstance(v, int) else out.append(f"str {v if len(v) > 1 else v * 2}")
    return out[0]


def nested_in_dead_arm(v: int | str) -> int:
    return (v if v > 1 else -v) if isinstance(v, int) else (len(v) if v else -1)


def no_annotation() -> list[int]:
    out: list[int] = []

    def add():
        out.append(1)

    add()
    add()
    return out


# ---- what the C++ around an operation depends on ---------------------------


class Version:
    def __gt__(self, other: str) -> bool:
        raise ValueError(other)

    def __lt__(self, other: str) -> bool:
        raise ValueError(other)


def older(v: Version) -> bool:
    return "1.0" < v


def newer(v: Version) -> bool:
    return "1.0" > v


@value_type
@dataclass
class Vec:
    x: float

    def mid(self, ends: tuple[Vec, Vec]) -> float:
        return (ends[0].x + ends[1].x) / 2.0 + self.x


@value_type
@dataclass
class Body:
    pos: Vec


class Animal:
    def noise(self) -> str:
        return "..."


class Dog(Animal):
    def noise(self) -> str:
        return "woof"


def as_animals(dogs: list[Dog]) -> list[Animal]:
    copied: list[Animal] = list(dogs)
    copied.append(Animal())
    return copied


@lru_cache(maxsize=None)
def cached(n: int) -> int:
    return n + 1


def test_loops() -> None:
    assert firsts([[1, 2], [3], [5, 6]]) == 9
    assert chained([1, 2, 3]) == [3, 8, 15]
    rows = [[1], [2, 3]]
    grown(rows, [8, 9])
    assert rows == [[1, 8, 9], [2, 3, 8, 9]]
    spread_rows([(rows[0], 2), (rows[1], 3)], [1])
    assert rows == [[1, 8, 9, 2], [2, 3, 8, 9, 3]]
    assert last_unread([Item("a"), Item("b")]) == "ab"
    assert merged({"a": 1, "b": 2}) == 12
    assert functions_in_a_loop([1, 2, 3]) == [1, 8, 3]
    assert quotients([7, 8, 9], [2, 3, 4]) == 76
    clamped = Clamped()
    assert clamped.feed([4, 20]) == 9
    assert clamped.seen == [4, 9]


def test_container_names() -> None:
    assert container_names() == [1, 1 + (2 + 3) + (3 + 4) + 4, 500 + 12 + 7]
    assert calls == ["a", "b", "b", "c", "d", "e"]
    assert SortedTable().run([1, 2]) == 5


def test_untyped() -> None:
    assert Counted().name == "a"
    assert counter == 1
    assert size(4) == 5
    assert size("abc") == 4
    assert shown(3) == "int 3"
    assert shown("x") == "str xx"
    assert nested_in_dead_arm(1) == -1
    assert nested_in_dead_arm("") == -1
    assert no_annotation() == [1, 1]


def test_surroundings() -> None:
    for compare in (older, newer):
        try:
            compare(Version())
            raise AssertionError("no error")
        except ValueError as e:
            assert str(e) == "1.0"
    assert Vec(1.0).mid((Vec(2.0), Vec(4.0))) == 4.0
    assert Body(Vec(3.0)).pos.x == 3.0
    dogs = [Dog(), Dog()]
    assert [a.noise() for a in as_animals(dogs)] == ["woof", "woof", "..."]
    assert len(dogs) == 2
    assert cached(1) + cached(1) == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(test_container_names, test_container_names.__name__)
    registry.add_test_method(test_untyped, test_untyped.__name__)
    registry.add_test_method(test_surroundings, test_surroundings.__name__)
