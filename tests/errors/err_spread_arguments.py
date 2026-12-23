# natpy-test: kind=error expect=error error-stage=check
# summary: a '*src' argument whose items do not fit '*args', or whose length is unknown, and one that spreads a fixed
#   tuple with too many items
# exercises: 03-semantics/functions-and-calls.md
# expect-error: incompatible type in '*' argument: 'str' is not assignable to 'int'
# expect-error: cannot spread '*' argument into 'two'
# expect-error: cannot spread '*' argument into 'len()'
# expect-error: cannot spread '*' argument into 'divmod()'
# expect-error: cannot spread '*' argument into 'str()'
# expect-error: cannot spread '*' argument into this call
# expect-error: too many positional arguments to 'two': expected at most 2, got 3
from __future__ import annotations


def total(*xs: int) -> int:
    return sum(xs)


def two(a: int, b: int) -> int:
    return a + b


def __main__() -> int:
    t = (1, 2, 3)
    xs = [1, 2]
    print(len(*[xs]), divmod(*xs), str(*xs), t.count(*xs))
    return total(*["a"]) + two(*[1, 2]) + two(*t)
