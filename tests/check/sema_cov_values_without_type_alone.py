# Values that no type fits, reported once a module has no other error (pipeline.md S5): open arms, returned lambdas, and
# conditional functions a type parameter would have to choose between.
from __future__ import annotations

from collections.abc import Callable, Iterator


class Empty[T]:
    pass


def fresh[T]() -> Empty[T]:
    return Empty()


def of_int[T, R = int](xs: list[T], g: R) -> list[T]:
    return xs


def each[T, R](xs: list[T], g: Callable[[T], R]) -> list[R]:
    return [g(x) for x in xs]


def once[R](g: Callable[[int], R]) -> R:
    return g(1)


def to_int(a: int) -> int:
    return a


def of_any(a: object) -> int:
    return 1


def open_arms(b: bool) -> None:
    x = Empty() if b else fresh()  # ERR cannot infer the type of this expression


def open_items() -> None:
    print([fresh()])  # ERR cannot infer the type of this expression


def a_lambda_for_an_int() -> None:
    b: list[float] = of_int([1], lambda x: x)  # ERR a function is not assignable to 'int'


def a_returned_lambda_for_an_int() -> None:
    g = lambda a: lambda b: a + b
    x: int = g(1)  # ERR the type of this expression is not known


def functions_of_two_types(b: bool) -> None:
    print(each([1], to_int if b else of_any))  # ERR the type of this expression is not known


def a_function_of_two_types(b: bool) -> None:
    once(to_int if b else of_any)  # ERR the type of this expression is not known


class Scales:
    def __mul__(self, o: object) -> int:
        return 1


def a_function_as_an_operand(s: Scales) -> None:
    s * to_int  # ERR a function is no operand of '*'


def items() -> Iterator[int]:
    yield 1


def called[R](g: Callable[[], R]) -> R:
    return g()


def a_generator_function_of_two(b: bool) -> None:
    called(items if b else items)  # ERR the type of this expression is not known


def __main__() -> int:
    return 0
