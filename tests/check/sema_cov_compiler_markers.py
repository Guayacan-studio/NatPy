# The decorators natpy knows, spelled or placed wrongly: each line's exact diagnostics (function-decorators.md §2,
# cpp-glue.md).
from __future__ import annotations

import os.path
from dataclasses import dataclass, field
from functools import cache
import math as m

from natpy import __cpp_include__, __instantiate__, __noexcept__

if True:
    from other_dataclasses import dataclass as either
else:
    from dataclasses import dataclass as either

TABLE: list[int] = [1]
FLAG: bool = True

__cpp_include__("<cstdint>", "<cstdio>")  # ERR __cpp_include__() takes one string-literal header name
__cpp_include__("<cstdint>", other=True)  # ERR __cpp_include__() takes one string-literal header name


@__cpp_include__  # ERR __cpp_include__() takes one string-literal header name
@__cpp_include__()  # ERR __cpp_include__() takes one string-literal header name
@__cpp_include__(3)  # ERR __cpp_include__() takes one string-literal header name
@__cpp_include__("<cstdint>", cpp_only=FLAG)  # ERR 'cpp_only' (True or False)
@__cpp_include__("<cstdint>", undef_capture=3)  # ERR a dict literal of symbol to int, float, bool or None
@__cpp_include__("<cstdint>", undef_capture={3: int})  # ERR a dict literal of symbol to int, float, bool or None
@__cpp_include__("<cstdint>", undef_capture={"": int})  # ERR a dict literal of symbol to int, float, bool or None
@__cpp_include__("<cstdint>", undef_capture={**{}})  # ERR a dict literal of symbol to int, float, bool or None
@__cpp_include__("<cstdint>", undef_capture={"A": str})  # ERR a dict literal of symbol to int, float, bool or None
@__cpp_include__("<cstdint>", undef_capture={"A": int, "B": float, "C": bool, "D": None}, cpp_only=True)
class Includes:
    x: int


@__instantiate__
class Bare[T]:  # ERR @__instantiate__ takes one or more non-empty string literals
    x: T


@__instantiate__("int64_t", x="a")
class Keyword[T]:  # ERR @__instantiate__ takes one or more non-empty string literals
    x: T


@__instantiate__(int)
class NoText[T]:  # ERR @__instantiate__ takes one or more non-empty string literals
    x: T


@__instantiate__("")
class EmptyText[T]:  # ERR @__instantiate__ takes one or more non-empty string literals
    x: T


@__noexcept__(1)
def no_bool() -> None:  # ERR @__noexcept__ takes no argument or one literal bool
    pass


@__noexcept__(True, False)
def two() -> None:  # ERR @__noexcept__ takes no argument or one literal bool
    pass


@__noexcept__(True, x=True)
def keyword() -> None:  # ERR @__noexcept__ takes no argument or one literal bool
    pass


@__noexcept__(True)
def well_formed() -> None:
    pass


@__inline__  # ERR '__inline__' is used without 'from natpy import __inline__'
def not_imported() -> None:
    pass


@lru_cache(maxsize=3)  # ERR decorator '@lru_cache' is not imported: import 'lru_cache' from 'functools'
def cached(x: int) -> int:
    return x


@unique  # ERR decorator '@unique' is not imported: import 'unique' from 'enum'
class NotImported:
    x: int


def classmethod(x: int) -> int:
    return x


@classmethod  # ERR decorator '@classmethod' refers to 'sema_cov_compiler_markers.classmethod' here
def shadowed(x: int) -> int:
    return x


@dataclass  # ERR decorator '@dataclass' on 'not_a_class' is not supported
def not_a_class() -> None:
    pass


@cache  # ERR class decorator '@cache' on 'NotAFunction' is not supported
class NotAFunction:
    x: int


@either  # ERR in one arm of a conditional import and 'dataclasses.dataclass' in the other
class Ambiguous:
    x: int


@TABLE[0]  # ERR class decorator on 'Computed' is not supported
class Computed:
    x: int


@TABLE[0].x  # ERR decorator on 'computed' is not supported
def computed() -> None:
    pass


@os.path.setter  # ERR decorator '@os.path.setter' on 'dotted' is not supported
def dotted() -> None:
    pass


class Property:
    @property
    def x(self) -> int:
        return 1

    @x.getter  # ERR decorator '@x.getter' on 'x' is not supported
    def x(self) -> int:
        return 2


def nested() -> int:
    @TABLE[0]  # ERR decorator on the nested function 'g' is not supported
    def g() -> int:
        return 1

    @unknown  # ERR decorator '@unknown' on the nested function 'h' is not supported
    def h() -> int:
        return 1

    return g() + h()


@dataclass(True)  # ERR @dataclass takes keyword options only
class Positional:
    x: int


@dataclass(**{})  # ERR @dataclass option '**' must be a literal True or False
class Mapped:
    x: int


@dataclass(match_args=False, weakref_slot=False)  # ERR @dataclass option 'match_args=False' is not supported
class NoMatchArgs:
    x: int


@dataclass(match_args=True, weakref_slot=True)  # ERR @dataclass option 'weakref_slot=True' is not supported
class WeakrefSlot:
    a: int = field(default=1, compare=FLAG)  # ERR field() option 'compare' must be a literal True or False
    b: int = field(default=1, repr=1)  # ERR field() option 'repr' must be a literal True or False
    c: int = field(default=1, init=FLAG)  # ERR field() option 'init' must be a literal True or False
    d: int = field(default=1, hash=FLAG)  # ERR field() option 'hash' must be a literal True or False
    e: int = field(default=1, compare=False, repr=False, init=False, hash=None)
