# natpy-test: kind=error expect=error error-stage=check
# summary: a union parameter needs a top-level function or method -- a nested
#   `def`'s own parameters are resolved through the ordinary (non-alternatives)
#   annotation path, so a real union there hits the same "only allowed in a
#   parameter annotation" rejection a local/field would (unions.md)
# expect-error: a union type is only allowed in a parameter annotation
from __future__ import annotations


class Cat:
    def sound(self) -> str:
        return "meow"


class Dog:
    def sound(self) -> str:
        return "woof"


def __main__() -> int:
    def speak(pet: Cat | Dog) -> str:
        return pet.sound()

    print(speak(Cat()))
    return 0