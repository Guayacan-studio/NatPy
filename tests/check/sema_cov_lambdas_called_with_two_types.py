# A lambda without parameter types takes them from its calls: a display that holds a parameter needs them to agree.
from __future__ import annotations

from collections.abc import Iterator


def gen(n: int) -> Iterator[int]:
    yield n


def a_list() -> None:
    mk = lambda n: [1, n]  # ERR the calls of this lambda give 'n' values of different types
    mk(1)
    mk("a")


def a_set() -> None:
    mk = lambda n: {n}  # ERR the calls of this lambda give 'n' values of different types
    mk(1)
    mk("a")


def a_dict() -> None:
    mk = lambda n: {n: 1}  # ERR the calls of this lambda give 'n' values of different types
    mk(1)
    mk("a")


def none_beside_a_number() -> None:
    mk = lambda n: [n]
    mk(1)
    mk(None)
    both = lambda n: [n]  # ERR the calls of this lambda give 'n' values of different types
    both(None)
    both(1)
    both("a")


def a_generator_beside_a_number() -> None:
    mk = lambda n: [n]  # ERR the calls of this lambda give 'n' values of different types
    mk(1)
    mk(gen(1))
    mk(x for x in [1])


def no_display_holds_the_parameter() -> None:
    mk = lambda n: n
    mk(1)
    mk("a")


def an_inner_lambda_holds_it() -> None:
    mk = lambda n: lambda: n
    mk(1)
    mk("a")


def an_unpacked_dict() -> None:
    mk = lambda n: {**n, "k": 1}
    mk({"a": 1})


def __main__() -> int:
    return 0
