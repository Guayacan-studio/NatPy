from __future__ import annotations
from lib import Item, Limits, Oops
from natpy import __emit_cpp__


class Open:
    """Each branch of the `#if` opens the same block."""

    i: Item
    __emit_cpp__("""
#ifdef NATPY_NEVER_DEFINED
int64_t raw() const {
#else
int64_t raw() {
#endif
    return 4; }""")

    def __init__(self, i: Item) -> None:
        self.i = i

    def get(self) -> int:
        return self.i.n + __emit_cpp__[int]("this->raw()")
