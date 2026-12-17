# natpy-test: kind=error expect=error
# summary: `typing.cast(T, x)` between two wholly unrelated generic instantiations must be a
#   compile error (03-semantics/generic-variance.md's static-only `cast` rule, audit #7) --
#   neither `evcu__Sink[Cat]` (a real subtype of `evcu__Sink[Dog]` would need Dog -> Cat, and
#   Cat/Dog share no subtype relation at all) nor `evcu__Sink[Dog]` licenses the other via
#   plan_conversion in either direction, so this is neither a sound widening view nor a genuine
#   narrowing downcast.
# exercises: 03-semantics/generic-variance.md
# expect-error: unrelated types
from __future__ import annotations
from typing import cast


class evcu__Animal:
    def speak(self) -> str:
        return "..."


class evcu__Cat(evcu__Animal):
    def speak(self) -> str:
        return "meow"


class evcu__Dog(evcu__Animal):
    def speak(self) -> str:
        return "woof"


class evcu__Sink[T]:
    def accept(self, value: T) -> None:
        pass


class evcu__CatSink(evcu__Sink[evcu__Cat]):
    def accept(self, value: evcu__Cat) -> None:
        pass


def __main__() -> int:
    cat_sink = evcu__CatSink()
    dog_sink = cast(evcu__Sink[evcu__Dog], cat_sink)  # Cat and Dog share no subtype relation
    dog_sink.accept(evcu__Dog())
    return 0
