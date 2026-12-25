# natpy-test: kind=error expect=error error-stage=check
# summary: a name bound only by a lambda, a comprehension or a nested function of the same function is not defined
#   outside it, and calling what a function's `__name__` or `__doc__` is, is no call
# expect-error: name 'o' is not defined
# expect-error: name 'i' is not defined
# expect-error: name 'inner' is not defined
# expect-error: name 'k' is not defined
# expect-error: name 'p' is not defined
# expect-error: '__name__' of a function is a 'str', which is not callable
# expect-error: '__doc__' of a function is a 'str', which is not callable
from __future__ import annotations


def of_a_lambda(xs: list[int]) -> int:
    best = max(xs, key=lambda o: -o)
    return best + o


def of_a_comprehension(xs: list[int]) -> list[int]:
    doubled = [i * 2 for i in xs]
    return doubled + [i]


def of_a_nested_function() -> int:
    def f(p: int) -> int:
        inner = p + 1
        return inner

    return f(1) + inner


def of_another_lambda(xs: list[int]) -> list[int]:
    xs.sort(key=lambda k: -k)
    return sorted(xs, key=lambda j: k)


def of_a_parameter() -> int:
    def f(p: int) -> int:
        return p

    return f(p)


def legal(xs: list[int]) -> int:
    ys = [last := x for x in xs]
    f = lambda q: q + len(ys)
    return f(last) + sum(x for x in xs for y in xs if x == y)


def names() -> None:
    names.__name__()
    names.__doc__()


def __main__() -> int:
    return 0
