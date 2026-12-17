# natpy-test: kind=error expect=error
# summary: a conversion whose own top-level class is a perfectly eligible view target can still
#   need a NESTED generic class's own view to realize a differing slot several levels down
#   (03-semantics/generic-variance.md, audit #14) -- `evnvi__Container[T]` is covariant and
#   eligible, but the type ARGUMENT it is converted through, `evnvi__Sink[Animal] ->
#   evnvi__Sink[Cat]`, itself needs a synthesized `evnvi__Sink__variance_view`, and
#   `evnvi__Sink` is `@final` (no subclass -- and so no view -- can be synthesized for it). This
#   must be a named, checker-level diagnostic rather than a codegen `static_assert` buried inside
#   the outer `Container` view's own generated body.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot use a variance view
from __future__ import annotations
from typing import final


class evnvi__Animal:
    def speak(self) -> str:
        return "..."


class evnvi__Cat(evnvi__Animal):
    def speak(self) -> str:
        return "meow"


@final
class evnvi__Sink[T]:
    def accept(self, value: T) -> None:
        pass


class evnvi__Container[T]:
    def get(self) -> T: ...


class evnvi__AnimalSinkContainer(evnvi__Container[evnvi__Sink[evnvi__Animal]]):
    def get(self) -> evnvi__Sink[evnvi__Animal]:
        return evnvi__Sink()


def __main__() -> int:
    c = evnvi__AnimalSinkContainer()
    # Container[T] is covariant and eligible; the nested evnvi__Sink[Animal] -> evnvi__Sink[Cat]
    # slot conversion is itself sound (contravariant, wide-to-narrow) but evnvi__Sink is @final.
    widened: evnvi__Container[evnvi__Sink[evnvi__Cat]] = c
    print(widened.get())
    return 0
