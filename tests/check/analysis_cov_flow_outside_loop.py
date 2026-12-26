# `break` and `continue` outside the body of a loop, which CPython refuses after parsing: each line's diagnostics.
from __future__ import annotations


def outside(a: bool) -> int:
    if a:
        break  # ERR 'break' outside loop
    else:
        continue  # ERR 'continue' not properly in loop
    return 1
    break  # ERR 'break' outside loop


def in_a_nested_function(xs: list[int]) -> None:
    for x in xs:
        def g() -> None:
            break  # ERR 'break' outside loop

        class_of = g
        if x:
            continue
        break
    else:
        continue  # ERR 'continue' not properly in loop
    while xs:
        try:
            break
        finally:
            xs = []
    else:
        for x in xs:
            pass
        else:
            break  # ERR 'break' outside loop


class C:
    def m(self) -> None:
        while True:
            for x in [1]:
                pass
            else:
                break
        continue  # ERR 'continue' not properly in loop


for i in [1]:
    class D:
        break  # ERR 'break' outside loop


def __main__() -> int:
    return 0
