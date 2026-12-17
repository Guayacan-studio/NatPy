# natpy-test: kind=error expect=error
# summary: a mixed (`in K, out V`) class must reject a conversion where only ONE of its two
#   slots moves in the sound direction (03-semantics/generic-variance.md's "Mixed-variance
#   contracts", audit #5's "every differing slot must be checked, not just the first"):
#   `evmw__Lookup[Animal, Animal] -> evmw__Lookup[Cat, Cat]` moves K the sound (contravariant,
#   wider-to-narrower) way but V the UNSOUND (covariant wants narrower-to-wider, this is the
#   reverse) way -- a caller holding the widened view could read out an `evmw__Cat` that is
#   really only ever an `evmw__Animal`.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot convert
from __future__ import annotations
from abc import abstractmethod


class evmw__Animal:
    def speak(self) -> str:
        return "..."


class evmw__Cat(evmw__Animal):
    def speak(self) -> str:
        return "meow"


class evmw__Lookup[K, V]:
    @abstractmethod
    def __getitem__(self, key: K) -> V: ...

    @abstractmethod
    def get(self, key: K) -> V | None: ...

    @abstractmethod
    def __contains__(self, key: K) -> bool: ...


class evmw__AnimalToAnimal(evmw__Lookup[evmw__Animal, evmw__Animal]):
    def __getitem__(self, key: evmw__Animal) -> evmw__Animal:
        return evmw__Animal()

    def get(self, key: evmw__Animal) -> evmw__Animal | None:
        return evmw__Animal()

    def __contains__(self, key: evmw__Animal) -> bool:
        return True


def __main__() -> int:
    impl = evmw__AnimalToAnimal()
    # K: Animal -> Cat is sound (contravariant); V: Animal -> Cat is NOT (covariant needs the
    # reverse direction) -- the whole conversion must still be rejected.
    wrong: evmw__Lookup[evmw__Cat, evmw__Cat] = impl
    print(wrong[evmw__Cat()].speak())
    return 0
