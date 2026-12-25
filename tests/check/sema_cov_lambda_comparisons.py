# A lambda is compared with None or looked up in a container, and a function by name with another; what else holds none.
from __future__ import annotations

from collections.abc import Callable


def fn(a: int) -> int:
    return a


def with_none_or_in_a_list(g: Callable[[int], int]) -> None:
    print((lambda q: q) is None, (lambda q: q) != None, (lambda q: q) in [g])


def of_known_type(h: Callable[[], int]) -> None:
    print((lambda: 1) == h)


def with_a_function(g: Callable[[int], int]) -> None:
    print((lambda q: q) == g)  # ERR a lambda is a new function each time: it is nothing else
    print(fn != (lambda q: q))  # ERR a lambda is a new function each time: it is nothing else
    print(g is (lambda q: q))  # ERR a lambda is a new function each time: it is nothing else
    print((lambda q: q) == (lambda q: q))  # ERR a lambda is a new function each time: it is nothing else


def with_an_object(o: object) -> None:
    print((lambda q: q) == o)  # ERR a function compares only with a function or None: call it to compare its result


def __main__() -> int:
    return 0
