# natpy-test: kind=error expect=error
# summary: a nullable element inside an otherwise-covariant generic argument must never narrow
#   into a non-nullable target slot (03-semantics/generic-variance.md, audit finding #6/#10): an
#   `evns__Cats` implementing `Iterable[evns__Cat | None]` is not assignable to `Iterable
#   [evns__Animal]`, even though `evns__Cat` derives `evns__Animal` and `Iterable`'s own `T`
#   infers covariant -- the caller's declared `Iterable[evns__Animal]` promises every element is
#   non-null, and nothing re-checks that at each yielded element. Before plan_conversion's own
#   nullable-source rule, checker.cpp's old class_derives_from-based licensing never looked at
#   nullability at all, so this widening silently passed the checker and only failed later, at
#   the C++ build, trying to pass a `NullableRef<evns__Cat>` where `__init__` wants a `Ref<
#   evns__Animal>`.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot narrow to the non-nullable
from __future__ import annotations
from collections.abc import Iterable, Iterator


class evns__Animal:
    def speak(self) -> str:
        return "..."


class evns__Cat(evns__Animal):
    def speak(self) -> str:
        return "meow"


class evns__Cats(Iterable[evns__Cat | None]):
    __items: list[evns__Cat | None]

    def __init__(self, items: list[evns__Cat | None]) -> None:
        self.__items = items

    def __iter__(self) -> Iterator[evns__Cat | None]:
        return self.__items.__iter__()


def evns__use(animals: Iterable[evns__Animal]) -> None:
    for a in animals:
        print(a.speak())


def __main__() -> int:
    cats = evns__Cats([evns__Cat(), None])
    evns__use(cats)  # Iterable[Cat | None] is not assignable to Iterable[Animal]
    return 0
