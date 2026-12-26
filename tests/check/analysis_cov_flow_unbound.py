# Names read where some path has not bound them: each line's diagnostics.
from __future__ import annotations


class P:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def deleted_by_the_last_pass(n: int) -> int:
    x = 1
    for i in range(n):
        print(x)  # ERR local variable 'x' is possibly unbound
        del x  # ERR local variable 'x' is possibly unbound
    return n


def bound_by_an_earlier_pass(a: bool) -> None:
    for i in range(3):
        if a:
            x = 1
        print(x)  # ERR local variable 'x' is possibly unbound


def read_by_finally(a: bool) -> int:
    try:
        if a:
            return 1
        x = 1
    finally:
        print(x)  # ERR local variable 'x' is possibly unbound
    return x


def finally_that_raises(a: bool) -> int:
    while True:
        try:
            if a:
                break
            y = 1
        finally:
            if a:
                raise ValueError("a")
    return y  # ERR local variable 'y' is possibly unbound


def __main__() -> int:
    return 0
