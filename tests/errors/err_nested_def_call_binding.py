# natpy-test: kind=error expect=error
# summary: calls of a nested def bind by parameter like CPython's, and a Callable value takes exactly its
#          positional arguments -- unknown, repeated or missing arguments are compile errors, and a nested def
#          whose calls bind keywords or defaults through its name cannot be rebound
# expect-error: nested def 'inner' got an unexpected keyword argument 'c'
# expect-error: nested def 'inner' got multiple values for argument 'a'
# expect-error: nested def 'inner' is missing the argument 'a'
# expect-error: nested def 'inner' takes 1 positional argument but more were given
# expect-error: nested def 'inner' is rebound in its scope, so a call cannot bind keywords or take defaults
# expect-error: nested def 'kw' has the keyword-only parameter 'b', so it has no positional Callable signature
# expect-error: cannot spread '*' arguments into a 'Callable[[int], int]' value
# expect-error: a 'Callable[[int], int]' value takes 1 argument, 2 given
# expect-error: a 'Callable[[int], int]' value takes positional arguments only
# expect-error: nested def 'spread' cannot collect *args or **kwargs
# expect-error: the branches are callables of different signatures
# expect-error: nested def 'g' rebinds 'g', which holds a 'int' here
# expect-error: 'k' is reassigned via 'nonlocal' inside nested def 'inner'
from __future__ import annotations

from typing import Callable


def other(a: int) -> int:
    return a


def outer(f: Callable[[int], int]) -> int:
    def inner(a: int, *, b: int = 2) -> int:
        return a + b

    total = inner(1, b=5)
    total += inner(1, c=3)
    total += inner(1, a=2)
    total += inner(b=1)
    total += inner(1, 2)
    inner = other
    total += f(1, 2)
    total += f(a=1)

    def spread(*xs: int) -> int:
        return len(xs)

    def kw(a: int, *, b: int = 1) -> int:
        return a + b

    g: Callable[[int, int], int] = kw
    total += f(*[1])
    return total


def neg(a: int, b: int) -> int:
    return a - b


def pick(c: bool, g: int) -> int:
    h = other if c else neg

    def g() -> int:
        return 1

    return 0


def holder() -> int:
    k = 0

    def inner() -> None:
        nonlocal k

        def k() -> int:
            return 2

    return 0
