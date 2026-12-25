# natpy-test: kind=case expect=run
# summary: a bare `isinstance(x, list)` / dict / set / frozenset on a union-expanded parameter (and on a container-typed operand) is decided per expansion -- the matching arm is true, every other arm is false -- instead of casting to a template name without arguments
# exercises: 01-type-system/unions.md, 03-semantics/control-flow.md, 01-type-system/generics.md

from __future__ import annotations

from collections.abc import Sequence

from test_registry import ITestRegistry


class Plain:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def size_of(x: int | list[int]) -> int:
    if isinstance(x, list):
        return len(x)
    return x


def kind_of(x: int | dict[str, int] | str | set[int]) -> str:
    if isinstance(x, dict):
        return "dict" + str(len(x))
    if isinstance(x, set):
        return "set" + str(len(x))
    if isinstance(x, str):
        return "str" + x
    return "int" + str(x)


def tuple_kind(x: Plain | list[int] | dict[str, int]) -> str:
    if isinstance(x, (list, dict)):
        return "container"
    return "plain"


def plain_not_list(p: Plain) -> bool:
    return isinstance(p, list) or isinstance(p, dict)


def set_siblings(s: set[int], f: frozenset[int]) -> str:
    return str(isinstance(s, set)) + str(isinstance(f, frozenset)) + str(isinstance(f, set))


def test_union_expansions() -> None:
    assert size_of(4) == 4
    assert size_of([1, 2, 3]) == 3
    assert kind_of(3) == "int3"
    assert kind_of({"a": 1}) == "dict1"
    assert kind_of({1, 2}) == "set2"
    assert kind_of("s") == "strs"
    assert tuple_kind(Plain(1)) == "plain"
    assert tuple_kind([1]) == "container"
    assert tuple_kind({"k": 1}) == "container"


def test_container_typed_operands() -> None:
    assert not plain_not_list(Plain(2))
    lst: list[int] = [1]
    assert isinstance(lst, list)
    d: dict[str, int] = {}
    assert isinstance(d, dict) and not isinstance(d, list)
    assert set_siblings({1}, frozenset([2])) == "TrueTrueFalse"


def is_tuple(xs: Sequence[int]) -> bool:
    return isinstance(xs, tuple)


def kind_of_object(o: object) -> str:
    return "tuple" if isinstance(o, (int, tuple)) and not isinstance(o, int) else "other"


def test_tuple_behind_an_abstract_type() -> None:
    assert is_tuple((1, 2)) and not is_tuple([1])
    assert kind_of_object((1, "a")) == "tuple" and kind_of_object("a") == "other" and kind_of_object(1) == "other"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_union_expansions, test_union_expansions.__name__)
    registry.add_test_method(test_container_typed_operands, test_container_typed_operands.__name__)
    registry.add_test_method(test_tuple_behind_an_abstract_type, test_tuple_behind_an_abstract_type.__name__)
