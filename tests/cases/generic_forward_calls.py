# natpy-test: kind=case expect=run
# summary: a generic method calling a generic free function defined later in the module (the template is declared
#   ahead of the classes, so two-phase lookup finds it), and a generic `T | None` result -- a ternary with a `None`
#   arm, an early `return None` -- instantiated with a tuple `T`
# exercises: 01-type-system/generics.md, 01-type-system/nullability.md

from __future__ import annotations

from test_registry import ITestRegistry


class Holder[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def first_and[U](self, d: U) -> str:
        return describe(self.items[0]) + describe(d)

    def count(self) -> int:
        return count_all(self.items)


class Stack[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def push(self, x: T) -> None:
        self.items.append(x)

    def peek(self) -> T | None:
        return self.items[-1] if self.items else None

    def peek_early_return(self) -> T | None:
        if not self.items:
            return None
        return self.items[-1]


def describe[X](x: X) -> str:
    return "<" + str(x) + ">"


def count_all[Y](xs: list[Y]) -> int:
    return len(xs)


def maybe_pair[T](x: T, ok: bool) -> tuple[T, T] | None:
    return (x, x) if ok else None


def test_generic_method_calls_later_generic_function() -> None:
    h = Holder[int]([4, 5])
    assert h.first_and("z") == "<4><z>"
    assert h.count() == 2


def test_nullable_tuple_type_argument() -> None:
    s = Stack[tuple[int, str]]()
    assert s.peek() is None
    assert s.peek_early_return() is None
    s.push((1, "a"))
    p = s.peek()
    assert p is not None
    assert p[0] == 1 and p[1] == "a"
    assert s.peek_early_return() == (1, "a")
    assert maybe_pair(3, True) == (3, 3)
    assert maybe_pair("a", False) is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_method_calls_later_generic_function,
                             test_generic_method_calls_later_generic_function.__name__)
    registry.add_test_method(test_nullable_tuple_type_argument, test_nullable_tuple_type_argument.__name__)
