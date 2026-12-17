# natpy-test: kind=error expect=error
# summary: capturing an @overload-declared (here, union-param-expansion-declared) function as a
#          value into a Callable[[...], R] slot needs one signature to match EXACTLY (unions.md's
#          Callable-capture rule) -- a target naming a type no arm declares (Dog, when the only
#          arms are Cat/Animal) has nothing to select
# expect-error: no signature of 'describe' matches Callable
from __future__ import annotations

from typing import Callable


class Animal:
    def sound(self) -> str:
        return "..."


class Cat(Animal):
    def sound(self) -> str:
        return "meow"


class Dog(Animal):
    def sound(self) -> str:
        return "woof"


def describe(a: Cat | Animal | None) -> str:
    if a is None:
        return "none"
    return a.sound()


def __main__() -> int:
    f: Callable[[Dog | None], str] = describe
    print(f(Dog()))
    return 0
