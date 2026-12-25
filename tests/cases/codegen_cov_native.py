# natpy-test: kind=native-only expect=run
# summary: what CPython cannot check. A protocol method whose body is only `...`, `pass`, a docstring or a constant raises
#   NotImplementedError when it is called and returns a value (CPython returns None). A class with hand-written C++
#   members releases what its declarations say: nothing for scalars and raw pointers, anything otherwise. A constant past
#   int64_t wraps. A native type may be `None` too. A `for` drives a class that derives from Iterator, and a generator
#   method of a value type hands its own copy of `self` to hand-written C++
# exercises: 01-type-system/primitives.md, 03-semantics/modules.md §6.4a, 04-compiler-internals/store-effects.md §2, 04-compiler-internals/noexcept-inference.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Final, Protocol, final
from typing import cast as typing_cast

import cython
from cython import cast
from cython.libcpp import vector
from natpy import __emit_cpp__, value_type


class Measured(Protocol):
    def dots(self) -> int: ...

    def documented(self) -> int:
        """doc only"""

    def passed(self) -> int:
        pass

    def constant(self) -> int:
        42

    def nothing(self) -> None: ...


class Stubs(Measured):
    pass


def is_stub(f: Callable[[], int]) -> bool:
    try:
        f()
    except NotImplementedError:
        return True
    return False


def twice(n: int) -> int:
    return n * 2


# CPython's `cast` checks nothing; the harness's stand-in cannot check a Callable.
def test_cast_of_a_function() -> None:
    assert typing_cast(Callable[[int], int], twice)(2) == 4


def test_stubs() -> None:
    s = Stubs()
    assert is_stub(lambda: s.dots()) and is_stub(lambda: s.documented())
    assert is_stub(lambda: s.passed()) and is_stub(lambda: s.constant())
    s.nothing()


@final
class Part:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def with_count(self, n: int) -> str:
        return self.tag + str(n)


# Scalars and raw pointers only: dropping one stores nothing.
@final
class Plain:
    __emit_cpp__("""public: int* _raw = nullptr; const char *_name = "";
    private: static constexpr long kLimit = 4; unsigned long _bits = 0;
    protected: mutable bool _flag = false; ;
    public:
    """)

    def __init__(self) -> None:
        pass


@final
class Pointers:
    __emit_cpp__("private:\n  int* _raw = nullptr;\n  std::size_t _n = 0;\n\npublic:\n")

    def __init__(self) -> None:
        pass


@final
class WithMethod:
    __emit_cpp__("public: int twice(int n) { return n * 2; }")

    def __init__(self) -> None:
        pass


@final
class WithType:
    __emit_cpp__("public: struct Inner; Inner* _p = nullptr;")

    def __init__(self) -> None:
        pass


@final
class Commented:
    __emit_cpp__("public: int _n = 0;  // times * two\n  int _m = 0;")

    def __init__(self) -> None:
        pass


@final
class OneWord:
    __emit_cpp__("public: int;")

    def __init__(self) -> None:
        pass


# A library container of numbers holds nothing to release.
@final
class Numbers:
    v: vector[cython.int]

    def __init__(self) -> None:
        self.v.push_back(cast(cython.int, 5))


class Host:
    word: OneWord
    commented: Commented
    numbers: Numbers
    part: Part
    plain: Plain
    pointers: Pointers
    method: WithMethod
    typed: WithType

    def __init__(self) -> None:
        self.part = Part("p")
        self.plain = Plain()
        self.pointers = Pointers()
        self.method = WithMethod()
        self.typed = WithType()
        self.word = OneWord()
        self.commented = Commented()
        self.numbers = Numbers()

    def new_word(self) -> int:
        self.word = OneWord()
        self.commented = Commented()
        return 5

    def new_numbers(self) -> int:
        self.numbers = Numbers()
        return int(self.numbers.v.size())

    def new_plain(self) -> int:
        self.plain = Plain()
        return 1

    def new_pointers(self) -> int:
        self.pointers = Pointers()
        return 2

    def new_method(self) -> int:
        self.method = WithMethod()
        self.part = Part("q")
        return 3

    def new_typed(self) -> int:
        self.typed = WithType()
        return 4


def test_glue_members() -> None:
    h = Host()
    assert h.part.with_count(h.new_plain()) == "p1" and h.part.with_count(h.new_pointers()) == "p2"
    assert h.part.with_count(h.new_method()) == "p3" and h.part.tag == "q"
    assert h.part.with_count(h.new_typed()) == "q4"
    assert h.part.with_count(h.new_word()) == "q5" and h.part.with_count(h.new_numbers()) == "q1"


WRAPPED: Final = 9223372036854775807 + 1
WRAPPED_DIFFERENCE: Final = -9223372036854775807 - 2
WRAPPED_SHIFT: Final = 3 << 63
WRAPPED_NEGATION: Final = -(-9223372036854775807 - 1)


def test_wrapped_constants() -> None:
    assert WRAPPED < 0 and WRAPPED_DIFFERENCE > 0 and WRAPPED_SHIFT == WRAPPED_NEGATION == WRAPPED


class Sample:
    level: cython.int | None

    def __init__(self) -> None:
        self.level = None


def or_one(x: cython.double | None) -> float:
    if x is None:
        return 1.0
    return x + 1


def test_optional_natives() -> None:
    s = Sample()
    assert s.level is None
    s.level = 4
    assert s.level is not None and s.level == 4
    assert or_one(2.5) == 3.5 and or_one(None) == 1.0
    levels: list[cython.int | None] = [None, 3]
    assert len(levels) == 2 and levels[0] is None and levels[1] == 3


class Countdown(Iterator[int]):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __iter__(self) -> Iterator[int]:
        return self

    def __next__(self) -> bool:
        self.n -= 1
        return self.n >= 0

    def __value__(self) -> int:
        return self.n


class Slow(Countdown):
    pass


def test_own_iterators() -> None:
    t = 0
    for k in Countdown(3):
        t = t * 10 + k
    for k in Slow(3):
        t = t * 10 + k
    assert t == 210210


@value_type
@dataclass
class Span:
    lo: int
    hi: int

    def steps(self) -> Iterator[int]:
        for k in range(self.lo, self.hi):
            yield k + width(self)
        yield __emit_cpp__[int]("[](const Span& s) { return s.hi * 100; }(*this)")


def width(s: Span) -> int:
    return s.hi - s.lo


def test_generator_of_a_value() -> None:
    assert [k for k in Span(1, 3).steps()] == [3, 4, 300]


def __main__() -> int:
    test_cast_of_a_function()
    test_stubs()
    test_glue_members()
    test_wrapped_constants()
    test_optional_natives()
    test_own_iterators()
    test_generator_of_a_value()
    return 0
