# natpy-test: kind=case expect=run
# summary: Calls and operators whose types come through a type parameter, a lambda or a class value: nullable operator results, `type[T]` arguments, lambdas that return lambdas, defaults of a Protocol's method
# exercises: 01-type-system/generics.md, 03-semantics/functions-and-calls.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from abc import ABC
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Protocol

from test_registry import ITestRegistry


class A:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x


class B(A):
    pass


class V:
    def __add__(self, o: V) -> V | None:
        return None

    def __neg__(self) -> V | None:
        return self

    def __mul__(self, o: Callable[[int], int]) -> int:
        return o(1)


# An operator of the bound that may give None does so for the type parameter too.
def nullable_results[T: V](a: T, b: T) -> str:
    c = a + b
    d = -a
    return f"{c is None} {d is None}"


class Plus1:
    def __add__(self, o: Plus1) -> int:
        return 1


class Plus2:
    def __add__(self, o: Plus2) -> int:
        return 2


# An operator every class of a constraint set has gives what they declare, not the type parameter.
def constrained_sum[T: (Plus1, Plus2)](a: T, b: T) -> int:
    return a + b


def test_operators_of_type_parameters() -> None:
    assert nullable_results(V(), V()) == "True False"
    assert constrained_sum(Plus1(), Plus1()) == 1 and constrained_sum(Plus2(), Plus2()) == 2
    assert V() * (lambda x: x + 1) == 2


def name_of[T](t: type[T]) -> str:
    return t.__name__


def of_class[T](t: type[T], x: T) -> bool:
    return t.__name__ == "A" and x is not None


def passes_its_class[U: A](a: type[A], x: U) -> bool:
    return of_class(a, x)


def passes_classes[T: A, U: A](a: type[A], t: type[T], u: type[U]) -> str:
    return name_of(u) + name_of(t) + name_of(a)


class K:
    def named[U: A](self, w: type, y: type[list[int]], z: type[U]) -> str:
        return name_of(z)


def test_class_values_through_generics() -> None:
    assert passes_classes(A, A, B) == "BAA" and K().named(A, list[int], B) == "B"
    assert passes_its_class(A, A())


def show[T](a: T) -> str:
    return "function"


def apply(f: Callable[[int], int]) -> int:
    return f(2)


# What `g(1)` returns goes where a function may.
def test_a_returned_lambda_as_an_argument() -> None:
    g = lambda a: lambda b: a + b
    g(1)
    assert apply(g(1)) == 3 and show(g(1)) == "function"


def inc(a: int) -> int:
    return a + 1


def dec(a: int) -> int:
    return a - 1


def mapped[T, R](xs: list[T], g: Callable[[T], R]) -> list[R]:
    return [g(x) for x in xs]


def widened(up: bool, g: Callable[[int], int]) -> Callable[[int], object]:
    return g if up else inc


def any_size(a: object) -> int:
    return len(str(a))


# Neither function's type is the slot's, nor the other's.
def of_two_types(up: bool, g: Callable[[int], int], h: Callable[[object], int]) -> str:
    k: Callable[[int], object] = (g if up else h) if len("a") == 1 else inc
    same: Callable[[int], object] = g if up else g
    return str(k(100)) if up else f"{k(100)} {same(100)}"


def test_conditional_functions() -> None:
    up = len("a") == 1
    assert mapped([1, 2], inc if up else dec) == [2, 3] and mapped([1, 2], dec if up else inc) == [0, 1]
    maybe: Callable[[int], object] | None = dec if up else None
    assert of_two_types(up, dec, any_size) == "99" and of_two_types(not up, dec, any_size) == "3 99" and maybe is not None and maybe(3) == 2
    assert widened(up, dec)(3) == 2 and widened(not up, dec)(3) == 4


class Scaled(Protocol):
    def by(self, *, a: int = 1, b: int = 2) -> int: ...


class Five:
    def by(self, *, a: int = 5, b: int = 2) -> int:
        return a * b


# A keyword-only parameter left out keeps the default of the class that has the method.
def by_three[T: Scaled](x: T) -> int:
    return x.by(b=3)


def test_defaults_behind_a_protocol() -> None:
    assert by_three(Five()) == 15


class Row:
    def __getitem__(self, i: int) -> str:
        return "abc"[i]


class Rows(Row):
    def __getitem__(self, i: int) -> str:
        return "xyz"[i]


def items[T: Row, M: OrderedDict[str, int]](x: T, ys: list[T], m: M) -> str:
    return x[0] + ys[0][1] + str(m["a"])


def ends[S: Sequence[int], L: list[int], Y: bytes](s: S, xs: L, y: Y) -> str:
    return f"{s[0]} {xs[-1]} {y[0]} {s[0:1]} {xs[1:]}"


def test_items_of_a_bounded_parameter() -> None:
    m: OrderedDict[str, int] = OrderedDict()
    m["a"] = 1
    assert items(Row(), [Row()], m) == "ab1" and items(Rows(), [Rows()], m) == "xy1"
    held: Sequence[int] = [7, 8]
    assert ends([1, 2], [3, 4], b"a") == "1 4 97 [1] [4]" and ends(held, [3, 4], b"a") == "7 4 97 [7] [4]"


class One[T]:
    text: str

    def __init__(self, x: object) -> None:
        self.text = str(x)


class Two[T, U]:
    text: str

    def __init__(self, x: object) -> None:
        self.text = str(x)


def nothing[T]() -> list[T]:
    return []


def test_constructions_that_say_no_type_argument() -> None:
    pairs = [(1, "a")]
    assert One(nothing()).text == "[]" and One([1]).text == "[1]" and Two(pairs).text == "[(1, 'a')]"


ended: list[str] = []


class Left(ABC):
    def __del__(self) -> None:
        ended.append("left")


class Right(ABC):
    def __del__(self) -> None:
        ended.append("right")


class Both(Left, Right):
    n: int = 3


class Own(Right, Left):
    n: int = 4

    def __del__(self) -> None:
        ended.append("own")


# Of two bases' `__del__`, an object has the first one's, or its class's own, as any other method.
def test_two_bases_with_a_finalizer() -> None:
    both = Both()
    own = Own()
    ended.clear()
    both.__del__()
    own.__del__()
    assert ended == ["left", "own"] and both.n + own.n == 7


def nothing_at_all() -> None:
    ended.append("called")


def caught(e: Exception, how: int) -> str:
    cause = None
    try:
        if how == 0:
            raise e from cause
        if how == 1:
            raise e from nothing_at_all()
        raise e from (None if how == 2 else None)
    except ValueError as raised:
        return f"{raised} {raised.__cause__ is None}"


def test_a_cause_that_is_none() -> None:
    ended.clear()
    assert [caught(ValueError(str(i)), i) for i in range(3)] == ["0 True", "1 True", "2 True"] and ended == ["called"]


def numbers() -> Iterator[int]:
    yield 1
    yield 2


def total(xs: Iterable[int]) -> int:
    return sum(xs)


def started(make: Callable[[], Iterator[int]]) -> int:
    return total(make())


def called[R](make: Callable[[], R]) -> R:
    return make()


def test_a_generator_function_as_a_value() -> None:
    assert started(numbers) == 3 and total(called(numbers)) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operators_of_type_parameters, test_operators_of_type_parameters.__name__)
    registry.add_test_method(test_class_values_through_generics, test_class_values_through_generics.__name__)
    registry.add_test_method(test_a_returned_lambda_as_an_argument, test_a_returned_lambda_as_an_argument.__name__)
    registry.add_test_method(test_conditional_functions, test_conditional_functions.__name__)
    registry.add_test_method(test_defaults_behind_a_protocol, test_defaults_behind_a_protocol.__name__)
    registry.add_test_method(test_items_of_a_bounded_parameter, test_items_of_a_bounded_parameter.__name__)
    registry.add_test_method(test_constructions_that_say_no_type_argument, test_constructions_that_say_no_type_argument.__name__)
    registry.add_test_method(test_two_bases_with_a_finalizer, test_two_bases_with_a_finalizer.__name__)
    registry.add_test_method(test_a_cause_that_is_none, test_a_cause_that_is_none.__name__)
    registry.add_test_method(test_a_generator_function_as_a_value, test_a_generator_function_as_a_value.__name__)
