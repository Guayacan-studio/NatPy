# natpy-test: kind=error expect=error
# summary: generic-variance.md's value-type erasure relation only licenses widening a covariant
#   slot's value-type argument to the *unqualified* `object` -- never to some other, narrower
#   reference class, even one that looks plausible as an "erasure target". A value type has no
#   subtype relation to any reference class at all (there is no inheritance chain to walk), so
#   `evg__Producer[int]` must stay NOT assignable to `evg__Producer[evg__Animal]`: only
#   `evg__Producer[object]` is a sound coercion target for a value-type argument. This is
#   unconditionally unsound for any concrete substitution, so checker.cpp's maybe_mark_covariant_view
#   detects this exact shape itself (value_type_narrowed_to_non_object_reference) and rejects it at
#   check time with its own diagnostic, rather than falling through to the C++ backend's own
#   compiler-specific static_cast failure text -- which isn't portable across C++ toolchains (it
#   phrases differently between clang and llvm-mingw's clang, breaking Windows CI while passing
#   locally on macOS clang).
# expect-error: cannot be narrowed to
from __future__ import annotations
from abc import abstractmethod


class evg__Producer[T]:
    @abstractmethod
    def value(self) -> T: ...


class evg__Animal:
    def speak(self) -> str:
        return "..."


class evg__IntProducer(evg__Producer[int]):
    __n: int

    def __init__(self, n: int) -> None:
        self.__n = n

    def value(self) -> int:
        return self.__n


def evg__use(p: evg__Producer[evg__Animal]) -> None:
    p.value().speak()


def __main__() -> int:
    evg__use(evg__IntProducer(3))  # evg__Producer[int] is not evg__Producer[evg__Animal]: unsound
    return 0
