# natpy-test: kind=native-only expect=run
# summary: what CPython cannot check. C++ members of a value type and of an enum; an include given twice, in angle brackets,
#   with typed and untyped captures, or empty; an explicit instantiation in a program; a static method redefined with no
#   result is a TypeError through an instance of its base; literals and casts of native scalars; a native type's bare name
# exercises: 04-compiler-internals/cpp-glue.md, 01-type-system/primitives.md, 01-type-system/classes-inheritance.md §5e
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import cython
from cython import cast, pointer
from natpy import __cpp_include__, __emit_cpp__, __instantiate__, value_type

__cpp_include__("", cpp_only=False)
__cpp_include__("cmath", undef_capture={"FP_ILOGB0": float, "NAN": None, "HUGE_VAL": bool}, cpp_only=False)
__cpp_include__("<climits>", undef_capture={"INT_MAX": int, "FP_ILOGB0": None}, cpp_only=False)

INT_MAX: int = 5


@__cpp_include__("<climits>", cpp_only=False)
@__instantiate__("int64_t")
class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


@value_type
@dataclass(frozen=True)
class Doubled:
    a: int
    __emit_cpp__("int64_t twice() const { return a * 2; }")


class Kind(Enum):
    A = 7
    __emit_cpp__("int64_t raw() const { return static_cast<int64_t>(_value); }")


class Answers:
    @staticmethod
    def n(x: int) -> int:
        return x

    def go(self) -> str:
        return str(self.n(3))


class Collects(Answers):
    @staticmethod
    def pair(a: str, b: str) -> int:
        return 0

    @staticmethod
    def rest(a: int, *b: str) -> int:
        return 0

    def both(self, first: bool) -> int:
        return self.pair("a", "b") if first else self.rest(1, "b")


class CollectsNumbers(Collects):
    @staticmethod
    def pair(*xs: int) -> int:
        return 1

    @staticmethod
    def rest(a: int, *b: int) -> int:
        return 1


class NoAnswer(Answers):
    @staticmethod
    def n(x: int) -> None:
        pass


def twice(v: Doubled) -> int:
    return __emit_cpp__[int]("v.twice()")


def raw(k: Kind) -> int:
    return __emit_cpp__[int]("k.raw()")


def largest() -> int:
    return __emit_cpp__[int]("natpy_captured_INT_MAX()")


def infinite() -> bool:
    return __emit_cpp__[bool]("natpy_captured_HUGE_VAL()")


def is_null(p: pointer) -> bool:
    return __emit_cpp__[bool]("p == nullptr")


def null() -> bool:
    return __emit_cpp__[bool]("is_null(nullptr)")


def test_glue_members() -> None:
    assert twice(Doubled(4)) == 8 and raw(Kind.A) == 7


def test_captures() -> None:
    assert largest() == 2147483647 and INT_MAX == 5 and infinite()
    assert Box(3).get() == 3


def test_static_without_result() -> None:
    assert Answers().go() == "3"
    try:
        NoAnswer().go()
    except TypeError as e:
        assert "NoAnswer.n() does not take the arguments or return the type of Answers.n()" in str(e)
        return
    assert False


def test_static_that_cannot_collect() -> None:
    assert Collects().both(True) == 0
    failed = 0
    for first in [True, False]:
        try:
            CollectsNumbers().both(first)
        except TypeError:
            failed += 1
    assert failed == 2 and CollectsNumbers.pair(1, 2) == 1


def test_native_literals() -> None:
    wrapped: cython.int = cast(cython.int, 3000000000)
    single: cython.float = cast(cython.float, 1)
    assert wrapped == -1294967296 and single == 1.0 and null()


def __main__() -> int:
    test_glue_members()
    test_captures()
    test_static_without_result()
    test_static_that_cannot_collect()
    test_native_literals()
    return 0
