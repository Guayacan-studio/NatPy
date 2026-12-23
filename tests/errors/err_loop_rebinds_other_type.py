# natpy-test: kind=error expect=error error-stage=check
# summary: a loop target stores into the variable of an enclosing block, which keeps its type
# expect-error: the loop stores 'str' into 'x', which already holds 'int'
from __future__ import annotations


def f(x: int) -> None:
    for x in ["a", "b"]:
        print(x)


def __main__() -> int:
    return 0
