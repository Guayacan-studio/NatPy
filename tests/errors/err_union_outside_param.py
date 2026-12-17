# natpy-test: kind=error expect=error error-stage=check
# summary: a real (2+ non-None-arm) union is legal only in a parameter
#   annotation (unions.md §1) -- everywhere else (a local, a field, a
#   generic argument like `list[A | B]`, a return type, a type alias, a
#   cast/isinstance target) is a compile-time error. This fixture's own
#   local-variable case is what a `list[Cat | Dog]` element access used to
#   silently miscompile against in C++ before this redesign (a union stored
#   in a container lost its arms); it is now rejected here at S4/S5 instead.
# expect-error: a union type is only allowed in a parameter annotation
from __future__ import annotations


class Cat:
    def sound(self) -> str:
        return "meow"


class Dog:
    def sound(self) -> str:
        return "woof"


def __main__() -> int:
    pets: list[Cat | Dog] = []
    return len(pets)