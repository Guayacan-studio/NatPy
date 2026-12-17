# natpy-test: kind=error expect=error
# summary: an @overload-declared dunder of a type parameter's bound has no
#          single result type in the generic body (the overload is chosen per
#          C++ instantiation), so it cannot be reached through the type
#          parameter (functions-and-calls.md §11)
# expect-error: is declared with @overload and cannot be reached through the type parameter
from __future__ import annotations

from dataclasses import dataclass
from typing import overload

from natpy import value_type


@value_type
@dataclass(frozen=True)
class Span:
    us: int

    @overload
    def __truediv__(self, other: Span) -> float: ...
    @overload
    def __truediv__(self, other: int) -> Span: ...
    def __truediv__(self, other: Span | int) -> float | Span:
        if isinstance(other, Span):
            return self.us / other.us
        return Span(self.us // other)


def ratio[T: Span](a: T, b: T) -> float:
    return a / b


def __main__() -> int:
    print(ratio(Span(1), Span(2)))
    return 0
