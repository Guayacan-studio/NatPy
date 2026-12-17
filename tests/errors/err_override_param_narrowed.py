# natpy-test: kind=error expect=error
# summary: an override NARROWING a base method's parameter type is unsound and must be rejected
#   (03-semantics/generic-variance.md §8's "Override parameter widening" -- a parameter is a
#   contravariant position, so an override may only accept as much as or more than the base
#   promised, never less). A caller reaching this method through the base's own (narrower)
#   contract may pass exactly the base's declared type -- here `eopn__Animal` -- which the
#   override's own narrower `eopn__Cat`-only body cannot soundly handle. This is the mirror image
#   of err_override_covariant_return_invariant_mismatch.py's return-type check, applied to a
#   parameter instead (interface.cpp's resolve_override_param_widening).
# exercises: 03-semantics/generic-variance.md
# expect-error: is narrower than
from __future__ import annotations


class eopn__Animal:
    def speak(self) -> str:
        return "..."


class eopn__Cat(eopn__Animal):
    def speak(self) -> str:
        return "meow"


class eopn__Parent:
    def accept(self, x: eopn__Animal) -> str:
        return x.speak()


# Unsound: the base promises to accept any eopn__Animal, but this override only accepts
# eopn__Cat -- a caller holding an eopn__Parent-typed reference could still pass a plain
# eopn__Animal (or another eopn__Animal subclass), a real type-safety hole.
class eopn__Child(eopn__Parent):
    def accept(self, x: eopn__Cat) -> str:
        return x.speak()


def __main__() -> int:
    p: eopn__Parent = eopn__Child()
    print(p.accept(eopn__Animal()))
    return 0
