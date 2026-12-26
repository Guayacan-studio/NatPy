from __future__ import annotations
from lib import Item, Limits, Oops
from natpy import __emit_cpp__


class Parted:
    """Each branch of the `#if` opens the same parenthesis."""

    i: Item
    __emit_cpp__("""
#ifdef NATPY_NEVER_DEFINED
int64_t raw(int32_t k =
#else
int64_t raw(int64_t k =
#endif
    6) { return k; }""")

    def __init__(self, i: Item) -> None:
        self.i = i

    def get(self) -> int:
        return self.i.n + __emit_cpp__[int]("this->raw()")


class Later:
    i: Item
    o: Oops | None

    def __init__(self, i: Item) -> None:
        self.i = i
        self.o = None
