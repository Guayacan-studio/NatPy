# natpy-test: kind=error expect=error
# summary: an in-place dunder (__iadd__) declared on an immutable type (a frozen @value_type dataclass) is a
#   compile-time error -- there is no C++ member for its body to mutate through (operators-dunders.md §4)
# exercises: 03-semantics/operators-dunders.md §4
# expect-error: __iadd__ cannot be declared on Counter: it is an immutable type
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Counter:
    value: int

    def __iadd__(self, other: int) -> Counter:
        return Counter(self.value + other)


def __main__() -> int:
    c = Counter(1)
    return 0
