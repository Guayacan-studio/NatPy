# natpy-test: kind=case expect=run
# summary: unpacking a `list[T]` in a generic body, and fields assigned by an unpacking in `__init__`
# exercises: 02-runtime-library/tuple.md §4a, 01-type-system/classes-inheritance.md §4a

from __future__ import annotations

from test_registry import ITestRegistry


def drop_first[K](order: list[K]) -> list[K]:
    old, *rest = order
    return rest


def ends[K](order: list[K]) -> tuple[K, K]:
    a, *_, b = order
    return (a, b)


def keys[K, V](pairs: list[tuple[K, V]]) -> list[K]:
    out: list[K] = []
    for k, v in pairs:
        out.append(k)
    first, second = pairs
    x, y = first
    out.append(x)
    return out


class Box[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def head(self) -> T:
        h, *rest = self.items
        return h

    def swapped(self) -> list[T]:
        a, b = self.items
        return [b, a]


class Resource:
    name: str
    log: list[str]
    first: str
    others: list[str]

    def __init__(self, name: str, log: list[str]) -> None:
        self.name, self.log = name, log
        (self.first, *self.others) = log


def test_generic_unpack() -> None:
    assert drop_first([1, 2, 3]) == [2, 3]
    assert drop_first(["a"]) == []
    assert ends([1.5, 2.0, 3.5]) == (1.5, 3.5)
    assert ends(["x", "y"]) == ("x", "y")
    assert keys([(1, "a"), (2, "b")]) == [1, 2, 1]
    assert Box([1, 2]).head() == 1
    assert Box(["p", "q"]).swapped() == ["q", "p"]
    try:
        Box([1]).swapped()
        assert False
    except ValueError as e:
        assert str(e) == "not enough values to unpack (expected 2, got 1)"


def test_fields_from_unpacking() -> None:
    r = Resource("a", ["x", "y", "z"])
    assert (r.name, r.first, r.others) == ("a", "x", ["y", "z"])
    assert len(r.log) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_unpack, test_generic_unpack.__name__)
    registry.add_test_method(test_fields_from_unpacking, test_fields_from_unpacking.__name__)
