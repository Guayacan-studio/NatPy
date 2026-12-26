# natpy-test: kind=case expect=run
# summary: isinstance() of a value seen through an abstract collection, of a set or a frozenset, and of the values with no class of their own (a fixed tuple, a range)
# exercises: 01-type-system/runtime-type-info.md, 01-type-system/nullability.md
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Collection, Iterable, Sequence, Sized

from test_registry import ITestRegistry


def through_text(s: Sequence[str]) -> str:
    if isinstance(s, str):
        return "str " + s.upper()
    return "items " + s[0]


def through_bytes(b: Iterable[int] | None) -> str:
    if isinstance(b, bytes):
        return "bytes " + b.decode()
    if isinstance(b, (bytearray, str)):
        return "bytearray"
    return "none" if b is None else "other"


def sized(z: Sized, c: Collection[str]) -> tuple[bool, bool, bool, bool]:
    return isinstance(z, str), isinstance(z, bytes), isinstance(z, tuple), isinstance(c, str)


def ordered(d: OrderedDict[str, int] | None) -> int:
    if isinstance(d, (list, dict)):
        assert d is not None
    if isinstance(d, dict):
        return d["a"]
    return -1


def either(c: bool, a: set[int], b: frozenset[int]) -> str:
    s = a if c else b
    kinds = f"{isinstance(s, set)} {isinstance(s, frozenset)} {isinstance(s, (set, list))} {isinstance(s, list)}"
    if isinstance(s, set):
        s.add(9)
        return kinds + " set " + str(len(s))
    return kinds


def of_a_union(x: str | Sequence[str]) -> str:
    if isinstance(x, str):
        return "str"
    return "sequence"


def is_tuple[T](x: T) -> bool:
    return isinstance(x, tuple)


def test_abstract_operands() -> None:
    assert through_text("ab") == "str AB"
    assert through_text(["ab"]) == "items ab" and through_text(("c",)) == "items c"
    assert through_bytes(b"q") == "bytes q" and through_bytes(bytearray(b"q")) == "bytearray"
    assert through_bytes([1]) == "other" and through_bytes(None) == "none"
    assert sized("a", "b") == (True, False, False, True)
    assert sized(b"a", ["b"]) == (False, True, False, False)
    assert ordered(OrderedDict([("a", 3)])) == 3 and ordered(None) == -1
    assert either(True, {1}, frozenset({2})) == "True False True False set 2"
    assert either(False, {1}, frozenset({2})) == "False True False False"
    items: Sequence[str] = ["b"]
    assert of_a_union("a") == "str" and of_a_union(items) == "sequence"


def check_values_without_a_class(t: tuple[int, str], u: tuple[int, ...] | None, r: range) -> None:
    pairs = [(1, 2)]
    assert not isinstance(pairs[0], int) and isinstance(pairs[0], tuple)
    assert isinstance(t, (int, tuple)) and not isinstance(t, (list, str))
    assert isinstance(t, Sized) and isinstance(r, Sized)
    assert isinstance(r, range) and not isinstance(r, (tuple, int)) and not isinstance([r][0], tuple)
    assert not isinstance(u, tuple)
    # CPython rejects a parameterized class here.
    try:
        assert isinstance(t, tuple[int, str]) and not isinstance(t, tuple[int, int])
        assert isinstance(r, Sequence[int]) and not isinstance(r, Sequence[str])
        assert isinstance(pairs[0], Sequence[int]) and not isinstance(t, Sequence[int])
    except TypeError:
        pass


def test_values_without_a_class() -> None:
    check_values_without_a_class((1, "a"), None, range(2))
    assert is_tuple((1, 2)) and not is_tuple([1]) and not is_tuple("a") and not is_tuple(1)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_abstract_operands, test_abstract_operands.__name__)
    registry.add_test_method(test_values_without_a_class, test_values_without_a_class.__name__)
