# natpy-test: kind=error expect=error
# summary: a call in a default value names parameters its callee has, and a callee known at compile time
# expect-error: the default value of parameter 'p0' of 'd0' passes keyword argument 'c', which the callee has no parameter for
# expect-error: the default value of parameter 'p1' of 'd1' passes keyword argument '**', which the callee has no parameter for
# expect-error: the default value of parameter 'p2' of 'd2' passes 'k', a keyword-only or variadic parameter
# expect-error: the default value of parameter 'p3' of 'd3' passes 'kw', a keyword-only or variadic parameter
# expect-error: the default value of parameter 'p4' of 'd4' passes keyword argument 'z'
# expect-error: the default value of parameter 'p5' of 'd5' passes keyword argument 'x'
# expect-error: the default value of parameter 'p6' of 'd6' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p7' of 'd7' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p8' of 'd8' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p9' of 'd9' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p10' of 'd10' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p11' of 'd11' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p12' of 'd12' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p13' of 'd13' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p14' of 'd14' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p15' of 'd15' calls with keyword arguments something this compiler cannot bind them to
# expect-error: the default value of parameter 'p16' of 'd16' passes keyword argument 'c'
# expect-error: the default value of field 'Made.x' passes keyword argument 'd'
# expect-error: the default value of field 'Made.y' passes keyword argument 'e'
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable


def ff(a: int, b: int = 2, /, c: int = 3, *r: int, k: int = 4, **kw: int) -> int:
    return a + c + k


def plain(a: int, b: int = 2) -> int:
    return a * 10 + b


def gen[T](a: T, b: int = 2) -> int:
    return b


class K:
    x: int
    y: int

    def __init__(self, x: int = 0, y: int = 1) -> None:
        self.x = x
        self.y = y

    @staticmethod
    def s(a: int, b: int = 2) -> int:
        return a * 10 + b

    @classmethod
    def c(cls, a: int, b: int = 2) -> int:
        return a * 10 + b

    @staticmethod
    def g[T](a: T, b: int = 2) -> int:
        return b

    def m(self, a: int, b: int = 2) -> int:
        return b


class Noinit:
    pass


class Bx[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @staticmethod
    def s(a: int, b: int = 2) -> int:
        return b


kk: K = K()
cb: Callable[[int, int], int] = plain


def handler(b: int) -> int:
    return b


def d0(p0: object = plain(1, c=5)) -> None:
    pass


def d1(p1: object = plain(1, **{})) -> None:
    pass


def d2(p2: object = ff(1, k=3)) -> None:
    pass


def d3(p3: object = ff(1, kw=3)) -> None:
    pass


def d4(p4: object = K(z=2)) -> None:
    pass


def d5(p5: object = Noinit(x=1)) -> None:
    pass


def d6(p6: object = gen(1, b=3)) -> None:
    pass


def d7(p7: object = K.g(1, b=3)) -> None:
    pass


def d8(p8: object = K.m(kk, 1, b=3)) -> None:
    pass


def d9(p9: object = Bx.s(1, b=3)) -> None:
    pass


def d10(p10: object = Bx(v=1)) -> None:
    pass


def d11(p11: object = cb(1, b=3)) -> None:
    pass


def d12(p12: object = nope(1, b=3)) -> None:
    pass


def d13(p13: object = math.gcd(1, b=3)) -> None:
    pass


def d14(p14: object = kk.m(1, b=3)) -> None:
    pass


def d15(p15: object = handler(1)(b=3)) -> None:
    pass


def d16(p16: object = [plain(1, c=3)]) -> None:
    pass


def fine(a: int = plain(a=1), c: int = ff(1, b=2, c=3), e: int = K.s(1, b=3), f: int = K.c(1, b=3), g: K = K(x=1)) -> None:
    pass


@dataclass
class Made:
    x: int = field(default_factory=lambda: plain(1, d=2))
    y: int = plain(1, e=2)


def __main__() -> int:
    return 0
