# natpy-test: kind=error expect=error error-stage=check
# summary: what an override of a `noexcept` slot or an explicit `@__noexcept__` may not do, and why, down to the call that
#   may raise: a getter opting out, a getter, a deleter and a setter that may raise, a body whose callee may raise, and
#   glue that is declared `nothrow` at module level but throws
# expect-error: getter 'half' of class 'Sub' cannot be @__noexcept__(False)
# expect-error: getter 'whole' of class 'Sub' may raise, but it overrides a noexcept getter
# expect-error: (calls fail, which may raise)
# expect-error: deleter 'whole' of class 'Sub' may raise
# expect-error: setter 'whole' of class 'Sub' may raise
# expect-error: 'explicit' is declared @__noexcept__ but may raise
# expect-error: this __emit_cpp__() is declared nothrow=True but calls `throw`
from __future__ import annotations

from abc import ABC, abstractmethod

from natpy import __emit_cpp__, __noexcept__

value: int = __emit_cpp__[int]("([]() -> int64_t { throw 1; }())", nothrow=True)


def fail(n: int) -> int:
    if n > 0:
        raise ValueError("fail")
    return n


def fail_again(n: int) -> int:
    return fail(n)


class Base:
    n: int

    def __init__(self) -> None:
        self.n = 1

    @property
    def half(self) -> int:
        return self.n

    @property
    def whole(self) -> int:
        return self.n

    @whole.setter
    @__noexcept__
    def whole(self, v: int) -> None:
        self.n = v

    @whole.deleter
    @__noexcept__
    def whole(self) -> None:
        self.n = 0


class Sub(Base):
    @property
    @__noexcept__(False)
    def half(self) -> int:
        return fail(self.n)

    @property
    def whole(self) -> int:
        return fail(self.n)

    @whole.setter
    def whole(self, v: int) -> None:
        self.n = fail(v)

    @whole.deleter
    def whole(self) -> None:
        self.n = fail(self.n)


class Quiet(ABC):
    @abstractmethod
    @__noexcept__
    def m(self) -> int: ...


@__noexcept__
def explicit(n: int) -> int:
    return fail(n) + fail_again(n)


def __main__() -> int:
    return 0
