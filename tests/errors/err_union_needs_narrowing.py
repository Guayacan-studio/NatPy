# natpy-test: kind=error expect=error error-stage=check
# summary: a union type is only allowed in a parameter annotation (unions.md
#   §1) -- a local variable's own declared type may never be one, even a
#   union of exactly the classes a function's own parameter accepts
# expect-error: a union type is only allowed in a parameter annotation
from __future__ import annotations


class Cat:
    def sound(self) -> str:
        return "meow"


class Dog:
    def sound(self) -> str:
        return "woof"


def only_cat(pet: Cat) -> str:
    return pet.sound()


def __main__() -> int:
    pet: Cat | Dog = Dog()
    print(only_cat(pet))
    return 0
