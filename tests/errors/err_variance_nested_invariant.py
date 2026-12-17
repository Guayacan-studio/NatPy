# natpy-test: kind=error expect=error
# summary: a nested invariant mismatch two levels down must still be rejected even though the
#   OUTER shape is a perfectly sound covariant one (03-semantics/generic-variance.md, audit
#   finding #10's "nested mismatch"): `evni__Box[T]` infers invariant (it exposes `T` as ordinary
#   mutable field storage), so `Iterable[evni__Box[evni__Cat]]` is NOT assignable to `Iterable
#   [evni__Box[evni__Animal]]`, even though `Iterable` itself is covariant and `evni__Cat` derives
#   `evni__Animal`. Before plan_conversion's own recursive walk, checker.cpp's old maybe_mark_
#   covariant_view only ever compared ONE level of generic arguments (`Box[Cat]` vs. `Box
#   [Animal]` as opaque, unrelated-looking types), so this nested clash silently fell through as
#   "unrelated" and only failed later, at the C++ build.
# exercises: 03-semantics/generic-variance.md
# expect-error: is invariant
from __future__ import annotations
from collections.abc import Iterable, Iterator


class evni__Animal:
    def speak(self) -> str:
        return "..."


class evni__Cat(evni__Animal):
    def speak(self) -> str:
        return "meow"


class evni__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value


class evni__Boxes(Iterable[evni__Box[evni__Cat]]):
    __items: list[evni__Box[evni__Cat]]

    def __init__(self, items: list[evni__Box[evni__Cat]]) -> None:
        self.__items = items

    def __iter__(self) -> Iterator[evni__Box[evni__Cat]]:
        return self.__items.__iter__()


def evni__use(boxes: Iterable[evni__Box[evni__Animal]]) -> None:
    for b in boxes:
        print(b.value.speak())


def __main__() -> int:
    boxes = evni__Boxes([evni__Box(evni__Cat())])
    evni__use(boxes)  # Iterable[Box[Cat]] is not assignable to Iterable[Box[Animal]]
    return 0
