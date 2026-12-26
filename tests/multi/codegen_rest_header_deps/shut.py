from __future__ import annotations
from lib import Item, Limits, Oops
from natpy import __emit_cpp__


class Shut:
    """Each branch of the `#if` closes the same parenthesis."""

    i: Item
    __emit_cpp__("""
int64_t raw(
#ifdef NATPY_NEVER_DEFINED
    int32_t k = 1)
#else
    int64_t k = 5)
#endif
{ return k; }""")

    def __init__(self, i: Item) -> None:
        self.i = i

    def get(self) -> int:
        return self.i.n + __emit_cpp__[int]("this->raw()")


class After:
    i: Item
    o: Oops | None

    def __init__(self, i: Item) -> None:
        self.i = i
        self.o = None
