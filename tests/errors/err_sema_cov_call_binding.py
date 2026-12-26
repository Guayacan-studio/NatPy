# natpy-test: kind=error expect=error
# summary: each argument of a call has one parameter to go to, and each parameter its argument
# expect-error: duplicate argument for parameter 'a' of 'fixed'
# expect-error: cannot spread '*' argument into 'fixed'
# expect-error: cannot spread '**' argument into 'fixed'
# expect-error: unknown keyword argument 'c'; 'fixed' has no parameter of that name
# expect-error: too many positional arguments to 'fixed': expected at most 2, got 3
# expect-error: missing required argument 'a' of 'fixed'
# expect-error: duplicate argument for parameter 'a' of 'open_ended'
# expect-error: cannot spread '*' argument into 'open_ended'
from __future__ import annotations

def fixed(a: int, b: int = 1) -> int:
    return a + b


def open_ended(a: int, *rest: int, b: int = 1, **more: int) -> int:
    return a


def wrong(xs: list[int], ks: dict[str, int]) -> None:
    fixed(1, a=2)
    fixed(1, 2, *xs)
    fixed(*xs)
    fixed(**ks)
    fixed(1, c=2)
    fixed(1, 2, 3)
    fixed()
    open_ended(1, a=2)
    open_ended(*xs)
    open_ended(1, 2, *xs, b=3, **ks)


def __main__() -> int:
    return 0
