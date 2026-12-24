# natpy-test: kind=error expect=error error-stage=check
# summary: an empty display inside the value of an unannotated variable has no element type
# expect-error: cannot infer element type of empty list literal '[]'
from __future__ import annotations


def f() -> None:
    x, y = {"b": []}, 2
    z = [[] for _ in range(2)]
    print(x, y, z)


def __main__() -> int:
    return 0
