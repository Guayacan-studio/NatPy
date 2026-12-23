# natpy-test: kind=case expect=run
# summary: values that reach a slot, an operator or a call through a narrower type than their own: None in unpacked
#   targets, one value for several targets, lists built for a wider element type, mappings with their mixin methods,
#   enums with their own __str__, constants read through an instance, x or a function that never returns
# exercises: 01-type-system/nullability.md, 02-runtime-library/collections.md, 03-semantics/control-flow.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, MutableMapping
from enum import Enum, IntEnum
from typing import Final, NoReturn

from test_registry import ITestRegistry


class Cell:
    cached: float | None = 1.0
    count: int | None = 2
    error: str | None = "x"


def test_none_in_an_unpacked_target() -> None:
    c = Cell()
    keep = len("a") == 1
    c.cached, c.error = None, None if keep else c.error
    assert c.cached is None and c.error is None
    c.count, c.cached = None, 2.5
    assert c.count is None and c.cached == 2.5


class Func:
    n: int = 3

    def __call__(self, *args: object | None) -> object | None:
        return self.n + len(args)


def test_one_value_for_several_targets() -> None:
    env: dict[str, object | None] = {}
    f = env["a"] = Func()
    assert f.n == 3 and len(env) == 1
    wide: list[object] = [0]
    k = wide[0] = 7
    assert k == 7 and wide == [7]


def made(kind: int) -> object | None:
    return Func() if kind else None


class Base:
    pass


class Adder(Base):
    def __call__(self, a: int) -> int:
        return a + 10


def called(f: Base) -> int:
    if isinstance(f, Adder):
        return f(2)
    return -1


def test_calls_of_narrowed_values() -> None:
    f = made(1)
    args: list[object | None] = [1, None, 3]
    assert isinstance(f, Func)
    assert f(1, 2) == 5 and f(*args) == 6
    assert [called(Adder()), called(Base())] == [12, -1]


def total(rows: list[object]) -> int:
    return len(rows)


class Day(IntEnum):
    MON = 0
    THU = 3


def test_lists_built_for_their_slot() -> None:
    a: list[object] = list(range(3))
    b: list[float] = list(range(3))
    c: list[object | None] = sorted(["b", "a"])
    d: list[str | None] = [None] * Day.THU
    assert a == [0, 1, 2] and sum(b) == 3.0 and c == ["a", "b"] and total(list("ab")) == 2 and d == [None, None, None]


def test_update_from_a_generator() -> None:
    d: dict[str, int] = {}
    d.update(zip("ab", [1, 2]))
    d.update((k, 5) for k in "cd")
    assert d == {"a": 1, "b": 2, "c": 5, "d": 5}


def test_sorting_pairs_with_a_function() -> None:
    d: dict[str, Callable[[int], int]] = {"b": lambda x: x + 1, "a": lambda x: x * 2}
    assert [(name, fn(5)) for name, fn in sorted(d.items())] == [("a", 10), ("b", 6)]


class Expiring(Mapping[str, int]):
    data: dict[str, int]
    reads: int

    def __init__(self) -> None:
        self.data = {"live": 1, "dead": -1}
        self.reads = 0

    def __getitem__(self, key: str) -> int:
        self.reads += 1
        if self.data[key] < 0:
            raise KeyError(key)
        return self.data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(["live"])

    def __len__(self) -> int:
        return 1


class Store(MutableMapping[str, int]):
    data: dict[str, int]

    def __init__(self) -> None:
        self.data = {}

    def __getitem__(self, key: str) -> int:
        return self.data[key]

    def __setitem__(self, key: str, value: int) -> None:
        self.data[key] = value

    def __delitem__(self, key: str) -> None:
        del self.data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self.data))

    def __len__(self) -> int:
        return len(self.data)


def test_mapping_mixins() -> None:
    e = Expiring()
    assert e.get("live") == 1 and e.get("nope") is None and e.get("dead", 0) == 0 and e.reads == 3
    assert "live" in e and "dead" not in e
    s = Store()
    s["b"] = 2
    assert s.setdefault("a", 1) == 1 and s.setdefault("a", 9) == 1
    assert list(s.items()) == [("a", 1), ("b", 2)] and list(s.keys()) == ["a", "b"] and list(s.values()) == [1, 2]
    assert s.pop("a", 0) == 1 and s.pop("a", 0) == 0 and len(s) == 1


def test_get_of_a_dict() -> None:
    d: dict[str, int | None] = {"a": None, "b": 1}
    assert d.get("a") is None and d.get("a", 5) is None and d.get("c", 5) == 5
    e = {"x": [1]}
    e.get("x", []).append(2)
    assert e["x"] == [1, 2] and e.get("y", [3]) == [3] and e.get("y") is None
    f = {1: 2.5}
    assert f.get(2, 1) == 1.0


class Kind(Enum):
    NUM = "number"
    TXT = "text"

    def __str__(self) -> str:
        return f"<{self.value}>"


class Side(Enum):
    L = 1
    R = 2

    def __repr__(self) -> str:
        return self.name


def test_enums() -> None:
    assert str(Kind.NUM) == "<number>" and f"{Kind.TXT}" == "<text>" and repr(Kind.NUM) == "<Kind.NUM: 'number'>"
    assert repr([Side.L, Side.R]) == "[L, R]" and str(Side.L) == "Side.L"
    k = Side.R
    assert len(Side) == 2 and k in Side and [s for s in Side] == [Side.L, Side.R]


def falsy(v: object) -> bool:
    return v is False


def test_object_is_a_bool() -> None:
    assert [falsy(False), falsy(True), falsy(0), falsy("x")] == [True, False, False, False]


class Limits:
    fee: Final[int] = 150
    cap: Final = 7


class Own(Limits):
    lim: Final[int] = 3

    def go(self) -> int:
        return self.fee + self.lim


def test_constants_through_an_instance() -> None:
    assert Own().go() == 153 and Limits().fee == 150 and Limits.fee == 150 and Own().cap == 7


class Parser:
    toks: list[str]

    def __init__(self) -> None:
        self.toks = ["a"]

    def accept(self, t: str) -> str | None:
        return t if t in self.toks else None

    def fail(self, msg: str) -> NoReturn:
        raise ValueError(msg)

    def expect(self, t: str) -> str:
        return self.accept(t) or self.fail(f"expected {t}")


def test_or_a_function_that_never_returns() -> None:
    p = Parser()
    assert p.expect("a") == "a"
    seen = ""
    try:
        p.expect("b")
    except ValueError as e:
        seen = str(e)
    assert seen == "expected b"


class Deque[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def __reversed__(self) -> Iterator[T]:
        for i in range(len(self.items) - 1, -1, -1):
            yield self.items[i]


def test_reversed_generator_method() -> None:
    d = Deque([1, 2, 3])
    assert [x for x in reversed(d)] == [3, 2, 1] and list(reversed(d)) == [3, 2, 1]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_in_an_unpacked_target, test_none_in_an_unpacked_target.__name__)
    registry.add_test_method(test_one_value_for_several_targets, test_one_value_for_several_targets.__name__)
    registry.add_test_method(test_calls_of_narrowed_values, test_calls_of_narrowed_values.__name__)
    registry.add_test_method(test_lists_built_for_their_slot, test_lists_built_for_their_slot.__name__)
    registry.add_test_method(test_update_from_a_generator, test_update_from_a_generator.__name__)
    registry.add_test_method(test_sorting_pairs_with_a_function, test_sorting_pairs_with_a_function.__name__)
    registry.add_test_method(test_mapping_mixins, test_mapping_mixins.__name__)
    registry.add_test_method(test_get_of_a_dict, test_get_of_a_dict.__name__)
    registry.add_test_method(test_enums, test_enums.__name__)
    registry.add_test_method(test_object_is_a_bool, test_object_is_a_bool.__name__)
    registry.add_test_method(test_constants_through_an_instance, test_constants_through_an_instance.__name__)
    registry.add_test_method(test_or_a_function_that_never_returns, test_or_a_function_that_never_returns.__name__)
    registry.add_test_method(test_reversed_generator_method, test_reversed_generator_method.__name__)
