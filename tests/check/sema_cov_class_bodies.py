# What a class body and the module top level may hold: each line's exact diagnostics (classes-inheritance.md §4b).
from __future__ import annotations

from enum import Enum
from natpy import __emit_cpp__, unlikely3  # ERR 'unlikely3' is not a recognized natpy export


class Other:
    x: int = 1


class Declares:
    """A docstring, `...`, `pass` and an unnamed constant declare nothing."""

    ...
    pass
    3
    x: int = 0


class Runs:
    x: int
    Other.x: int = 3  # ERR this statement in the body of class 'Runs' is not supported
    a = b = 1  # ERR this statement in the body of class 'Runs' is not supported
    c, d = 1, 2  # ERR this statement in the body of class 'Runs' is not supported
    print("hi")  # ERR this statement in the body of class 'Runs' is not supported
    Other  # ERR this statement in the body of class 'Runs' is not supported
    Other.x  # ERR this statement in the body of class 'Runs' is not supported
    -1  # ERR this statement in the body of class 'Runs' is not supported
    ()  # ERR this statement in the body of class 'Runs' is not supported
    lambda: 1  # ERR this statement in the body of class 'Runs' is not supported
    x or 1  # ERR this statement in the body of class 'Runs' is not supported
    __emit_cpp__  # ERR this statement in the body of class 'Runs' is not supported
    x += 1  # ERR this statement in the body of class 'Runs' is not supported
    if True:  # ERR this statement in the body of class 'Runs' is not supported
        y: int = 1

    class Nested:  # ERR this statement in the body of class 'Runs' is not supported
        pass


class Color(Enum):
    RED = GREEN = 1  # ERR 'NAME = value' members of an Enum, one per statement
    BLUE = 2

    @classmethod
    class Nested:  # ERR this statement in the body of class 'Color' is not supported
        pass


class Aliases:
    def f(self) -> int:
        return 1

    g = f
    g.x = f  # ERR this statement in the body of class 'Aliases' is not supported


class Glue:
    __emit_cpp__("int good;")
    __emit_cpp__()  # ERR __emit_cpp__() in a class body declares C++ members: it takes the text alone
    __emit_cpp__("int a;", "int b;")  # ERR it takes the text alone, one string literal
    __emit_cpp__(3)  # ERR it takes the text alone, one string literal
    __emit_cpp__("int c;", nothrow=True)  # ERR it takes the text alone, one string literal


class Receivers:
    def none() -> int:  # ERR method 'none' of class 'Receivers' takes no 'self'
        return 1

    def keyword_only(*, x: int) -> int:  # ERR method 'keyword_only' of class 'Receivers' takes no 'self'
        return x

    def keywords(**options: int) -> int:  # ERR method 'keywords' of class 'Receivers' takes no 'self'
        return 1

    @classmethod
    def made() -> int:  # ERR method 'made' of class 'Receivers' takes no 'self'
        return 1

    @staticmethod
    def free() -> int:
        return 1


Other.x: int = 2  # ERR its target must be a name
__all__ = ["Other"]
first = second = 1  # ERR module-level variable must have a type annotation
DEBUG: bool = True
match DEBUG:  # ERR 'match' is not allowed at module top level, which only declares
    case _:
        pass


class Positions:
    __match_args__ = ("x", 1)  # ERR '__match_args__' must be a tuple of attribute names written as string literals


class ListOfPositions:
    __match_args__: list[str] = ["x"]  # ERR '__match_args__' must be a tuple of attribute names written as string literals


if DEBUG:  # ERR 'if' is not allowed at module top level
    print("a")
if True:
    import math  # the block is no import block, so only its other statement is reported
    late: int = 1  # ERR statement of kind 'AnnAssign' is not allowed in a module-level conditional import block
