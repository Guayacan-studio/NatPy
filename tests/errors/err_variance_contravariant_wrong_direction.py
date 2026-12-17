# natpy-test: kind=error expect=error
# summary: the WRONG direction of a contravariant conversion must still be rejected
#   (03-semantics/generic-variance.md): `evcw__Sink[Cat]` does not convert to `evcw__Sink
#   [Animal]` -- a consumer of Cats cannot stand in for a consumer of any Animal (a caller could
#   feed it a Dog). Only the reverse (`Sink[Animal] -> Sink[Cat]`, generic_variance_contravariant.
#   py's own positive fixtures) is sound.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot convert
from __future__ import annotations


class evcw__Animal:
    def speak(self) -> str:
        return "..."


class evcw__Cat(evcw__Animal):
    def speak(self) -> str:
        return "meow"


class evcw__Dog(evcw__Animal):
    def speak(self) -> str:
        return "woof"


class evcw__Sink[T]:
    def accept(self, value: T) -> None:
        pass


class evcw__CatSink(evcw__Sink[evcw__Cat]):
    def accept(self, value: evcw__Cat) -> None:
        pass


def __main__() -> int:
    cat_sink = evcw__CatSink()
    animal_sink: evcw__Sink[evcw__Animal] = cat_sink  # unsound: Sink[Cat] is not Sink[Animal]
    animal_sink.accept(evcw__Dog())
    return 0
