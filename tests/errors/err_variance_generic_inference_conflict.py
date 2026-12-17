# natpy-test: kind=error expect=error
# summary: generic-function type-argument inference (03-semantics/generic-variance.md, audit
#   #4) must report a real conflict instead of silently picking the first binding: `list[T]`'s
#   own `T` is invariant (collections.md §6 -- `list` stays invariant, unlike `Iterable`/
#   `Sequence`), so two `list[T]` arguments binding it to two UNRELATED element types
#   (`evgc__Cat` and `evgc__Dog`, siblings under `evgc__Animal`, neither a subtype of the other)
#   is a genuine conflict, named by type parameter.
# exercises: 03-semantics/generic-variance.md
# expect-error: conflicting inferred types
from __future__ import annotations


class evgc__Animal:
    def speak(self) -> str:
        return "..."


class evgc__Cat(evgc__Animal):
    def speak(self) -> str:
        return "meow"


class evgc__Dog(evgc__Animal):
    def speak(self) -> str:
        return "woof"


def evgc__combine[T](a: list[T], b: list[T]) -> None:
    pass


def __main__() -> int:
    cats: list[evgc__Cat] = [evgc__Cat()]
    dogs: list[evgc__Dog] = [evgc__Dog()]
    evgc__combine(cats, dogs)  # invariant T: Cat and Dog cannot both bind it
    return 0
