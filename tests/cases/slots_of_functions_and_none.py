# natpy-test: kind=case expect=run
# summary: the slots a call leaves for its instantiation to say: a None into a `T | None` of the enclosing generic, a
#   `-> None` function where a `Callable` returns the callee's own `T | None` or `list[T] | None`, an overloaded function
#   as a nullable Callable; a default of `next()` that is a function, a None key of a dict, and one property read twice
#   in a comparison of functions
# exercises: 04-compiler-internals/conversion-ir.md, 04-compiler-internals/operator-ir.md, 01-type-system/generics.md §7

from collections.abc import Callable
from typing import overload

from test_registry import ITestRegistry


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def put(self, v: T) -> None:
        self.v = v

    def last(self, v: T, w: T) -> None:
        self.v = w


class MaybeBox[T](Box[T | None]):
    def clear(self) -> None:
        self.put(None)

    def clear_others[U](self, b: Box[int | None], c: Box[U | None]) -> None:
        b.put(None)
        c.last(None, w=None)


def clear[T](b: Box[T | None]) -> None:
    b.put(None)


def test_none_of_a_type_parameter() -> None:
    b = Box[int | None](3)
    clear(b)
    assert b.v is None
    b.put(4)
    s = MaybeBox[str]("a")
    c = Box[str | None]("b")
    s.clear_others(b, c)
    assert s.v == "a" and b.v is None and c.v is None
    s.clear()
    assert s.v is None


def nothing() -> None:
    pass


def runs[T](f: Callable[[], T]) -> T:
    return f()


def gives[T](f: Callable[[], T | None]) -> bool:
    return f() is not None


def gives_list[T](f: Callable[[], list[T] | None]) -> bool:
    return f() is not None


class Runner[T]:
    def gives(self, f: Callable[[], T | None]) -> bool:
        return f() is not None


def test_function_without_a_result() -> None:
    runs(nothing)
    assert not gives(nothing) and not gives_list(nothing)
    assert not Runner[int]().gives(nothing) and not Runner[str]().gives(nothing)


@overload
def echo(x: int) -> int: ...
@overload
def echo(x: str) -> str: ...
def echo(x: int | str) -> int | str:
    return x


def call(f: Callable[[int], int] | None) -> int:
    return 0 if f is None else f(3)


def test_overload_in_a_nullable_slot() -> None:
    f: Callable[[int], int] | None = echo
    assert call(echo) == 3 and call(f) == 3 and call(None) == 0


def two(x: int) -> int:
    return x * 2


def three(x: int) -> int:
    return x * 3


def test_function_default_of_next() -> None:
    assert next(iter([two]), three)(3) == 6
    assert next((f for f in [two] if f(1) == 1), three)(3) == 9


def test_none_as_a_key() -> None:
    d: dict[str | None, int] = {"a": 1, None: 2}
    k: str | None = "a" if len(d) > 2 else None
    d[k] = 4
    d[None] += 1
    assert d["a"] == 1 and d[None] == 5 and d[k] == 5
    del d[k]
    assert len(d) == 1


class Counting:
    reads: int = 0

    @property
    def function(self) -> Callable[[int], int]:
        self.reads += 1
        return two


def test_functions_read_twice() -> None:
    c = Counting()
    assert c.function == c.function
    assert c.reads == 2


class Twice:
    def __rmatmul__(self, other: int) -> int:
        return other * 2


def reflected[T: Twice](x: int, t: T) -> int:
    return x @ t


def test_reflected_operator_of_a_bound() -> None:
    assert reflected(3, Twice()) == 6


def test_untyped_lambda() -> None:
    f = lambda x: x is None
    assert f(None) and not f(3)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_of_a_type_parameter, test_none_of_a_type_parameter.__name__)
    registry.add_test_method(test_function_without_a_result, test_function_without_a_result.__name__)
    registry.add_test_method(test_overload_in_a_nullable_slot, test_overload_in_a_nullable_slot.__name__)
    registry.add_test_method(test_function_default_of_next, test_function_default_of_next.__name__)
    registry.add_test_method(test_none_as_a_key, test_none_as_a_key.__name__)
    registry.add_test_method(test_functions_read_twice, test_functions_read_twice.__name__)
    registry.add_test_method(test_reflected_operator_of_a_bound, test_reflected_operator_of_a_bound.__name__)
    registry.add_test_method(test_untyped_lambda, test_untyped_lambda.__name__)
