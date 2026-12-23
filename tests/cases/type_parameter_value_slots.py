# natpy-test: kind=case expect=run
# summary: a value of a type parameter in a slot of another type -- an `object`, a branch, a comparison, the nested
#   arguments of a generic alias -- for instantiations stored as a number, a handle and a nullable.
# exercises: 01-type-system/generics.md, 03-semantics/type-aliases.md, 04-compiler-internals/conversion-ir.md

from __future__ import annotations

from collections.abc import Callable, Sequence

from test_registry import ITestRegistry


class tpslots__Point:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, o: object) -> bool:
        return isinstance(o, tpslots__Point) and o.n == self.n

    def __hash__(self) -> int:
        return self.n


def tpslots__show(o: object) -> str:
    return str(o)


class tpslots__Box[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def first(self, x: T | None) -> T:
        return x or self.items[0]

    def second(self, x: T | None, y: T | None) -> T | None:
        return x and y

    def pick(self, b: bool, x: T) -> object:
        return x if b else "z"

    def pick_nullable(self, b: bool, x: T | None) -> object | None:
        return x if b else "z"

    def either(self, x: T, y: str) -> object:
        return x or y

    def nested(self, b: bool, c: bool, x: T) -> object:
        return (x if b else "z") if c else 3

    def in_list(self, x: T) -> list[object]:
        return [x, 1, "a"]

    def in_nullable_list(self, x: T | None) -> list[object | None]:
        return [x, 1, None]

    def in_dict(self, x: T) -> dict[str, object]:
        return {"a": x}

    def shown(self, x: T) -> str:
        return tpslots__show(x) + tpslots__show(x if x is not None else 1)

    def same(self, x: T, o: object) -> bool:
        return x == o

    def differs(self, x: T, o: object) -> bool:
        return o != x

    def same_nullable(self, x: T | None, o: object | None) -> bool:
        return x == o


def test_type_parameter_branches() -> None:
    n = tpslots__Box[int]([1, 2])
    assert (n.first(None), n.first(0), n.first(5)) == (1, 1, 5)
    assert n.second(3, 4) == 4 and n.second(None, 4) is None
    s = tpslots__Box[str](["a"])
    assert s.first(None) + s.first("") + s.first("z") == "aaz"
    m = tpslots__Box[int | None]([None, 2])
    assert m.first(None) is None and m.first(4) == 4


def test_type_parameter_into_object() -> None:
    n = tpslots__Box[int]([])
    assert str([n.pick(True, 1), n.pick(False, 1), n.either(0, "e"), n.either(3, "e")]) == "[1, 'z', 'e', 3]"
    assert n.pick_nullable(True, None) is None and str(n.pick_nullable(True, 4)) == "4"
    assert str([n.nested(True, True, 2), n.nested(False, True, 2), n.nested(True, False, 2)]) == "[2, 'z', 3]"
    assert str(n.in_list(3)) == "[3, 1, 'a']" and str(n.in_dict(9)) == "{'a': 9}"
    assert str(n.in_nullable_list(None)) == "[None, 1, None]" and str(n.in_nullable_list(1)) == "[1, 1, None]"
    assert n.shown(3) == "33"
    s = tpslots__Box[str]([])
    assert str([s.pick(True, "1"), s.either("", "e")]) == "['1', 'e']" and s.pick_nullable(True, None) is None
    assert str(s.in_list("x")) == "['x', 1, 'a']" and s.shown("k") == "kk"
    m = tpslots__Box[int | None]([None])
    assert str([m.pick(True, 1), m.either(None, "e")]) == "[1, 'e']" and m.pick_nullable(True, None) is None
    assert str(m.in_list(3)) == "[3, 1, 'a']" and str(m.in_nullable_list(None)) == "[None, 1, None]"
    assert m.shown(3) == "33" and m.same(3, 3)


def test_type_parameter_equals_object() -> None:
    n = tpslots__Box[int]([])
    assert n.same(1, 1) and not n.same(1, "1") and n.differs(1, 2) and not n.differs(1, 1.0)
    assert n.same_nullable(None, None) and not n.same_nullable(1, None) and n.same_nullable(1, 1)
    s = tpslots__Box[str]([])
    assert s.same("1", "1") and not s.same("1", 1) and s.same_nullable("a", "a") and not s.same_nullable(None, "a")
    p = tpslots__Box[tpslots__Point]([])
    assert p.same(tpslots__Point(1), tpslots__Point(1)) and not p.same(tpslots__Point(1), 1)
    assert p.differs(tpslots__Point(1), tpslots__Point(2))


type tpslots__Table[T] = dict[str, list[T]]
type tpslots__Unary[T] = Callable[[T], T]
type tpslots__Split[A, B] = Callable[[A, list[B]], tuple[A, B]]
type tpslots__Thunk[T] = Callable[[], T]
type tpslots__Holes[T] = list[T | None]
type tpslots__Deep[T] = list[dict[str, tuple[T, list[T]]]]
type tpslots__Runs[T] = list[tuple[T, ...]]


class tpslots__Rows[T]:
    rows: tpslots__Table[T]

    def __init__(self) -> None:
        self.rows = {}

    def put(self, k: str, v: T) -> None:
        if k not in self.rows:
            self.rows[k] = []
        self.rows[k].append(v)


def tpslots__twice(f: tpslots__Unary[int], x: int) -> int:
    return f(f(x))


def test_generic_alias_nested_arguments() -> None:
    table: tpslots__Table[float] = {"a": [1.5], "b": []}
    assert table["a"] == [1.5] and table["b"] == []
    add: tpslots__Unary[int] = lambda x: x + 1
    assert tpslots__twice(add, 3) == 5
    split: tpslots__Split[str, int] = lambda a, bs: (a, bs[0])
    assert split("k", [4, 5]) == ("k", 4)
    thunk: tpslots__Thunk[str] = lambda: "thunk"
    assert thunk() == "thunk"
    holes: tpslots__Holes[int] = [1, None]
    names: tpslots__Holes[str] = [None, "s"]
    assert holes == [1, None] and names == [None, "s"]
    deep: tpslots__Deep[int] = [{"a": (1, [2, 3])}]
    assert deep[0]["a"] == (1, [2, 3])
    runs: tpslots__Runs[int] = [(1, 2), (3,)]
    assert len(runs[1]) == 1 and runs[0] == (1, 2)
    rows = tpslots__Rows[int]()
    rows.put("a", 3)
    rows.put("a", 4)
    assert rows.rows["a"] == [3, 4]


def tpslots__count(xs: Sequence[object]) -> int:
    return len(xs)


def test_branches_of_unrelated_lists() -> None:
    many = len("a") == 1
    p = [1, 2]
    q = [tpslots__Point(1)]
    assert tpslots__count(p if many else q) == 2
    nested: list[Sequence[object]] = [p if many else q, q]
    assert len(nested[0]) == 2 and len(nested[1]) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_type_parameter_branches, test_type_parameter_branches.__name__)
    registry.add_test_method(test_type_parameter_into_object, test_type_parameter_into_object.__name__)
    registry.add_test_method(test_type_parameter_equals_object, test_type_parameter_equals_object.__name__)
    registry.add_test_method(test_generic_alias_nested_arguments, test_generic_alias_nested_arguments.__name__)
    registry.add_test_method(test_branches_of_unrelated_lists, test_branches_of_unrelated_lists.__name__)
