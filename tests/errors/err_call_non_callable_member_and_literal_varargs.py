# natpy-test: kind=error expect=error error-stage=check
# summary: a call on a non-callable property or field, a non-literal argument (or a spread) to `*args: LiteralString`, and a local rebound to another type, whose error names the first binding
# expect-error: 'length' is a property of 'Vec' of type 'float', not a method
# expect-error: 'x' is a field of 'Vec' of type 'float', not a method
# expect-error: argument to LiteralString parameter '*parts' must be a string literal
# expect-error: (a '*' spread cannot be proved literal)
# expect-error: 'record' was first bound here, which makes it 'int'
from __future__ import annotations
from typing import Callable, LiteralString


class Vec:
    x: float
    cb: Callable[[int], int]

    def __init__(self) -> None:
        self.x = 1.0
        self.cb = lambda i: i + 1

    @property
    def length(self) -> float:
        return self.x


def join(*parts: LiteralString) -> int:
    return len(parts)


def pack(freed: int) -> int:
    if freed > 0:
        record = freed * 4
        print(record)
    else:
        record = [1, 2]
    return 0


def __main__() -> int:
    v = Vec()
    n = v.length()
    m = v.x()
    k = v.cb(3)
    s = str(n)
    join("a", "b" + "c")
    join("a", s)
    names = ["x"]
    join(*names)
    return 0
