# natpy-test: kind=error expect=error
# summary: statements and targets with nothing to bind
# expect-error: 'global nothing' names no variable of the module: declare it at module level ('nothing: <type> = <value>')
# expect-error: bare 'yield' (no value) is not supported -- NatPy generators only support 'yield <expr>'
# expect-error: cannot delete attribute 'x'
# expect-error: cannot unpack a value that may be None: 'tuple[int, int] | None' (narrow it with 'is not None' first)
# expect-error: cannot unpack a value that may be None: 'list[int] | None' (narrow it with 'is not None' first)
# expect-error: unsupported comprehension target: expected a name or a tuple/list of targets
# expect-error: '__emit_cpp__' is used without 'from natpy import __emit_cpp__' -- the cpp-glue primitives must be imported like any other non-builtin symbol before use (docs/04-compiler-internals/cpp-glue.md)
# expect-error: '.name' needs a concrete enum class: a bare 'IntEnum'/'StrEnum' erases to its underlying int/str
# expect-error: argument of type 'int' cannot bind parameter 'v' of 'grade', declared 'Enum': only a class declared 'class X(Enum)' is accepted here
from __future__ import annotations

from enum import Enum, IntEnum
from typing import Iterator


def undeclared() -> None:
    global nothing
    nothing = 1


def silent() -> Iterator[int]:
    yield


class Holder:
    x: int

    def __init__(self) -> None:
        self.x = 1


def pair() -> tuple[int, int] | None:
    return None


def targets(h: Holder, xs: list[int], maybe: list[int] | None) -> None:
    del h.x
    a, b = pair()
    c, d = maybe
    counts = [1 for h.x in xs]


def glue() -> None:
    __emit_cpp__("x")


def grade(v: Enum) -> None:
    print(v.name)


def level(v: IntEnum) -> str:
    return v.name


def bounds() -> None:
    grade(3)


def __main__() -> int:
    return 0
