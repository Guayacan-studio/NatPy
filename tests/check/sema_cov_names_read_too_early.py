# A local read before it is bound is no function, whatever slot it stands in: only the definite assignment check reports it.
from __future__ import annotations


def takes(a: int) -> None:
    pass


def into_slots() -> None:
    x: int = y  # ERR local variable 'y' referenced before assignment
    takes(y)  # ERR local variable 'y' referenced before assignment
    y = 1
    print(x)


def __main__() -> int:
    return 0
