# natpy-test: kind=error expect=error error-stage=check
# summary: float32 arithmetic is checked: a float literal outside cython.float's finite normal range
#   cannot initialize one, and a nullable Python number is not accepted by an operator dunder's
#   native scalar parameter, and min()/max() cannot compare a uint64 with a signed integer
# exercises: 01-type-system/primitives.md
# expect-error: float literal is outside the finite normal range of 'cython.float' and would not keep its value; use a 'cython.double'
# expect-error: no matching operator overload for 'V * float'
# expect-error: 'max()' cannot compare a 64-bit unsigned integer with a signed one: no type holds both; cython.cast one operand first

from dataclasses import dataclass

import cython
from cython.libc.stdint import uint64_t
from natpy import value_type


@dataclass(frozen=True)
@value_type
class V:
    x: cython.float

    def __mul__(self, s: cython.float) -> V:
        return V(self.x * s)


def scale(v: V, o: float | None) -> V:
    return v * o


def widest(u: uint64_t) -> int:
    return max(u, -1)


def __main__() -> int:
    z: cython.float = 1e40
    print(z, scale(V(1.0), 2.0).x)
    return 0
