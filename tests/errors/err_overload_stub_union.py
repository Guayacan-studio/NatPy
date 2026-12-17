# natpy-test: kind=error expect=error error-stage=resolve
# summary: an @overload stub names one concrete type per parameter -- a union
#   there is rejected outright, even though the same union would be legal
#   (and expanded) on an ordinary, non-stubbed function (unions.md)
# expect-error: an @overload signature names one type per parameter
from __future__ import annotations

from typing import overload


class Cat:
    def sound(self) -> str:
        return "meow"


class Dog:
    def sound(self) -> str:
        return "woof"


@overload
def speak(pet: Cat | Dog) -> str: ...
@overload
def speak(pet: str) -> str: ...
def speak(pet: object) -> str:
    return "?"


def __main__() -> int:
    print(speak(Cat()))
    return 0