# natpy-test: kind=error expect=error error-stage=check
# summary: a name only a comprehension's walrus binds, read after it: the comprehension may run no item at all
# expect-error: local variable 'y' is possibly unbound
# expect-error: local variable 'z' is possibly unbound
from __future__ import annotations


def total(xs: list[int]) -> int:
    a = sum((y := x + 1) for x in xs)
    b = [(z := x) for x in xs]
    return a + len(b) + y + z


def __main__() -> int:
    print(total([1]))
    return 0
