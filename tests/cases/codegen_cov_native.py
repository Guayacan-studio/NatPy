# natpy-test: kind=native-only expect=run
# summary: what CPython cannot check. A protocol method whose body is only `...`, `pass`, a docstring or a constant raises
#   NotImplementedError when it is called and returns a value (CPython returns None). A class with hand-written C++
#   members releases what its declarations say: nothing for scalars and raw pointers, anything otherwise
# exercises: 04-compiler-internals/store-effects.md §2, 04-compiler-internals/noexcept-inference.md
from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, final
from typing import cast as typing_cast

import cython
from cython import cast
from cython.libcpp import vector
from natpy import __emit_cpp__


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
        self.numbers = Numbers()

    def new_word(self) -> int:
        self.word = OneWord()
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


def __main__() -> int:
    test_cast_of_a_function()
    test_stubs()
    test_glue_members()
    return 0
