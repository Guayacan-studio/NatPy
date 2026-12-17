# natpy-test: kind=error expect=error
# summary: a type parameter used as a plain input by an INHERITED method (`evi__Base.put`) must
#   still force its subclass's own instantiation of it invariant, even though the subclass's own
#   body never mentions the parameter as an input at all (`evi__Sub` only adds `get() -> T`).
#   Before the base-clause contribution fix (03-semantics/generic-variance.md, audit finding #2),
#   inference only ever walked a class's own fields/methods -- a base clause like
#   `evi__Sub[T](evi__Base[T])` contributed nothing at all, so `evi__Sub`'s own `T` wrongly
#   inferred covariant purely from `get`'s return, as if `put` didn't exist. That let an unsound
#   evi__Sub[Cat] -> evi__Sub[Animal] widening through: a caller holding the widened view could
#   `.put()` an unrelated Animal into what the original caller still thinks is an evi__Sub[Cat].
# exercises: 03-semantics/generic-variance.md
# expect-error: is invariant
from __future__ import annotations


class Animal:
    def speak(self) -> str:
        return "..."


class Cat(Animal):
    def speak(self) -> str:
        return "meow"


class evi__Base[T]:
    _value: T

    def __init__(self, value: T) -> None:
        self._value = value

    def put(self, value: T) -> None:
        self._value = value


# No occurrence of `T` as a parameter anywhere in THIS class's own body -- only
# the inherited `put` (evi__Base's own) uses it as an input at all.
class evi__Sub[T](evi__Base[T]):
    def __init__(self, value: T) -> None:
        super().__init__(value)

    def get(self) -> T:
        return self._value


def evi__use_sub(sub: evi__Sub[Animal]) -> str:
    return sub.get().speak()


def __main__() -> int:
    cats: evi__Sub[Cat] = evi__Sub(Cat())
    print(evi__use_sub(cats))  # evi__Sub[Cat] is not evi__Sub[Animal]: T is invariant here
    return 0
