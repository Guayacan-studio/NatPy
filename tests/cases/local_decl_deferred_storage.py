# natpy-test: kind=case expect=run
# summary: a local declared ahead of its first assignment keeps working for every storage shape and every later use -- reference, tuple-of-references, @value_type and type-parameter locals (no C++ default state), str augmented assignment, isinstance/None narrowing, capture by a nested def, and a comprehension variable or lambda parameter reusing the local's name without inheriting its storage
# exercises: 03-semantics/control-flow.md, 01-type-system/nullability.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from natpy import value_type
from test_registry import ITestRegistry


class Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class Leaf(Base):
    size: int

    def __init__(self, tag: str, size: int) -> None:
        super().__init__(tag)
        self.size = size


@value_type
@dataclass(frozen=True)
class Point:
    x: float
    y: float


def narrowed_by_isinstance(flag: bool) -> int:
    if flag:
        n: Base = Leaf("leaf", 7)
    else:
        n = Base("base")

    if isinstance(n, Leaf):
        return n.size

    return len(n.tag)


def narrowed_by_none_check(flag: bool) -> int:
    if flag:
        m: Base | None = Base("abc")
    else:
        m = None

    if m is not None:
        return len(m.tag)

    return 0


def tuple_of_references(flag: bool) -> str:
    if flag:
        t = (Base("q"), 1)
    else:
        t = (Base("r"), 2)

    return t[0].tag + str(t[1])


def value_type_local(flag: bool) -> float:
    if flag:
        p = Point(1.0, 2.0)
    else:
        p = Point(3.0, 5.0)

    p = Point(p.x * 2, p.y)
    return p.x + p.y


def pick[T](flag: bool, a: T, b: T) -> T:
    if flag:
        r = a
    else:
        r = b

    return r


def str_augmented(flag: bool) -> str:
    if flag:
        s = "a"
    else:
        s = "b"

    s += "c"
    s += s
    return s


def callable_local(flag: bool) -> int:
    if flag:
        f: Callable[[int], int] = lambda v: v + 1
    else:
        f = lambda v: v * 2

    return f(10)


def optional_value_local(flag: bool) -> int:
    if flag:
        o: int | None = 4
    else:
        o = None

    if o is None:
        return -1

    return o * 2


def captured_by_nested_def(flag: bool) -> str:
    if flag:
        b = Base("x")
    else:
        b = Base("y")

    def show() -> str:
        return b.tag + "!"

    return show()


class Elem:
    w: int

    def __init__(self, w: int) -> None:
        self.w = w


def use(e: Elem, o: object) -> int:
    return e.w


def predeclared_loop_targets(elems: list[Elem], items: list[object]) -> int:
    element: Elem
    item: object
    element = elems[0]
    n = 0
    for element, item in zip(elems, items):
        n += use(element, item)

    made = [use(Elem(1), item) for item in items]
    return n + len(made) + element.w


def predeclared_target_narrowed(items: list[Base]) -> int:
    total = 0
    child: Base
    for child in items:
        if isinstance(child, Leaf):
            total += child.size

    return total


def predeclared_target_in_generator(items: list[Base]) -> Iterable[Leaf]:
    child: Base
    for child in items:
        if isinstance(child, Leaf):
            yield child


def comprehension_reuses_name(flag: bool) -> list[str]:
    if flag:
        item = Base("outer")
    else:
        item = Base("other")

    tags = [item.tag for item in [Base("i1"), Base("i2")]]
    tags.append(item.tag)
    return tags


def lambda_param_reuses_name(flag: bool) -> int:
    if flag:
        k = Elem(3)
    else:
        k = Elem(4)

    double = lambda k: k * 2
    return double(5) + k.w


def test_narrowed_by_isinstance() -> None:
    assert narrowed_by_isinstance(True) == 7
    assert narrowed_by_isinstance(False) == 4


def test_narrowed_by_none_check() -> None:
    assert narrowed_by_none_check(True) == 3
    assert narrowed_by_none_check(False) == 0


def test_tuple_of_references() -> None:
    assert tuple_of_references(True) == "q1"
    assert tuple_of_references(False) == "r2"


def test_value_type_local() -> None:
    assert value_type_local(True) == 4.0
    assert value_type_local(False) == 11.0


def test_type_parameter_local() -> None:
    assert pick(True, "a", "b") == "a"
    assert pick(False, 1, 2) == 2
    assert pick(True, Elem(3), Elem(4)).w == 3


def test_str_augmented() -> None:
    assert str_augmented(True) == "acac"
    assert str_augmented(False) == "bcbc"


def test_callable_local() -> None:
    assert callable_local(True) == 11
    assert callable_local(False) == 20


def test_optional_value_local() -> None:
    assert optional_value_local(True) == 8
    assert optional_value_local(False) == -1


def test_captured_by_nested_def() -> None:
    assert captured_by_nested_def(True) == "x!"
    assert captured_by_nested_def(False) == "y!"


def test_predeclared_loop_targets() -> None:
    items: list[object] = [1, 2]
    assert predeclared_loop_targets([Elem(3), Elem(4)], items) == 13


def test_predeclared_target_narrowed() -> None:
    items: list[Base] = [Leaf("a", 1), Base("b"), Leaf("c", 2)]
    assert predeclared_target_narrowed(items) == 3


def test_predeclared_target_in_generator() -> None:
    items: list[Base] = [Leaf("a", 1), Base("b"), Leaf("c", 2)]
    sizes = 0
    for leaf in predeclared_target_in_generator(items):
        sizes += leaf.size
    assert sizes == 3


def test_comprehension_reuses_name() -> None:
    assert comprehension_reuses_name(True) == ["i1", "i2", "outer"]


def test_lambda_param_reuses_name() -> None:
    assert lambda_param_reuses_name(True) == 13
    assert lambda_param_reuses_name(False) == 14


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_narrowed_by_isinstance, test_narrowed_by_isinstance.__name__)
    registry.add_test_method(test_narrowed_by_none_check, test_narrowed_by_none_check.__name__)
    registry.add_test_method(test_tuple_of_references, test_tuple_of_references.__name__)
    registry.add_test_method(test_value_type_local, test_value_type_local.__name__)
    registry.add_test_method(test_type_parameter_local, test_type_parameter_local.__name__)
    registry.add_test_method(test_str_augmented, test_str_augmented.__name__)
    registry.add_test_method(test_callable_local, test_callable_local.__name__)
    registry.add_test_method(test_optional_value_local, test_optional_value_local.__name__)
    registry.add_test_method(test_captured_by_nested_def, test_captured_by_nested_def.__name__)
    registry.add_test_method(test_predeclared_loop_targets, test_predeclared_loop_targets.__name__)
    registry.add_test_method(test_predeclared_target_narrowed, test_predeclared_target_narrowed.__name__)
    registry.add_test_method(test_predeclared_target_in_generator, test_predeclared_target_in_generator.__name__)
    registry.add_test_method(test_comprehension_reuses_name, test_comprehension_reuses_name.__name__)
    registry.add_test_method(test_lambda_param_reuses_name, test_lambda_param_reuses_name.__name__)
