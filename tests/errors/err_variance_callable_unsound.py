# natpy-test: kind=error expect=error
# summary: an unsound Callable-to-Callable conversion must be rejected (03-semantics/
#   generic-variance.md, audit #6): `Callable[[Cat], None] -> Callable[[Animal], None]` would let
#   a caller pass any `Animal` (e.g. a `Dog`) into a handler that only ever promised to accept a
#   `Cat` -- the reverse of the sound direction (a `Callable[[Animal], None]` widens to
#   `Callable[[Cat], None]`, generic_variance_mixed.py's own positive fixture). Before this was
#   routed through plan_conversion, checker.cpp's old "any Callable accepts any Callable"
#   overload-selection shortcut had nothing to say about a plain assignment at all, and this
#   shape simply reached C++ with no runtime or compile-time check either way.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot convert
from __future__ import annotations
from typing import Callable


class evcbu__Animal:
    def speak(self) -> str:
        return "..."


class evcbu__Cat(evcbu__Animal):
    def speak(self) -> str:
        return "meow"


def evcbu__cat_handler(c: evcbu__Cat) -> None:
    pass


def __main__() -> int:
    narrow: Callable[[evcbu__Cat], None] = evcbu__cat_handler
    wide: Callable[[evcbu__Animal], None] = narrow  # unsound: reverse of Callable's own direction
    wide(evcbu__Animal())
    return 0
