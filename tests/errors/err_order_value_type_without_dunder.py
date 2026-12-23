# natpy-test: kind=error expect=error
# summary: ordering two values of a @value_type that has neither the operator's dunder nor the reflected one
# exercises: 03-semantics/operators-dunders.md §8
# expect-error: '>' not supported between 'Bare' and 'Bare'
# expect-error: '<=' not supported between 'Half' and 'Half'
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@value_type
@dataclass
class Bare:
    n: int


@value_type
@dataclass
class Half:
    n: int

    def __lt__(self, o: Half) -> bool:
        return self.n < o.n


def __main__() -> int:
    a, b = Bare(1), Bare(2)
    print(a > b)
    c, d = Half(1), Half(2)
    print(c > d, c <= d)
    return 0
