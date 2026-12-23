# natpy-test: kind=error expect=error error-stage=check
# summary: a value stored through `global` is held to the module variable's type
# expect-error: 'str' is not assignable to 'int'
from __future__ import annotations

G: int = 1


def put() -> None:
    global G
    G = "a"


def __main__() -> int:
    return 0
