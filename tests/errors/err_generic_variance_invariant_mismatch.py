# natpy-test: kind=error expect=error
# summary: a type parameter whose actual usage mixes an input (parameter) and an output (return)
#   position infers invariant (03-semantics/generic-variance.md) -- unlike Iterable/Iterator,
#   Box[Derived] stays NOT assignable to Box[Base]: the mismatch is real (a caller holding the
#   Box[Base] view could .put() an unrelated Base into what the original caller still thinks is a
#   Box[Derived]), so it is correctly left to fail exactly as any other invariant generic
#   mismatch does (known-gaps.md #5) -- no covariant view is synthesized for it. Rejected at check
#   time with a portable diagnostic (checker.cpp's maybe_mark_covariant_view) rather than left to
#   the C++ backend's own compiler-specific text, which isn't stable across toolchains -- clang says
#   "no matching function for call to ...", MSVC's cl.exe says "cannot convert argument 1 from ...".
# expect-error: is invariant
from __future__ import annotations


class Animal:
    def speak(self) -> str:
        return "..."


class Cat(Animal):
    def speak(self) -> str:
        return "meow"


# `T` appears both as `put`'s parameter (an input position) and `get`'s return
# (an output position) -- real usage forces this to infer invariant, exactly
# the way real mypy would also infer (and exactly the way `list[T]`'s own
# `append`/`__getitem__` pair already does).
class evm__Box[T]:
    __value: T

    def __init__(self, value: T) -> None:
        self.__value = value

    def get(self) -> T:
        return self.__value

    def put(self, value: T) -> None:
        self.__value = value


def evm__use_box(box: evm__Box[Animal]) -> str:
    return box.get().speak()


def __main__() -> int:
    cats: evm__Box[Cat] = evm__Box(Cat())
    print(evm__use_box(cats))  # evm__Box[Cat] is not evm__Box[Animal]: T is invariant here
    return 0
