from __future__ import annotations
from lib import Item, Limits, Oops
from natpy import __emit_cpp__


class Closed:
    """Each branch of the `#if` closes the same block."""

    i: Item
    __emit_cpp__("""
#define NATPY_TEST_FOUR \\
    4
int64_t raw() const {
#ifdef NATPY_NEVER_DEFINED
    return 1; }
#else
    return NATPY_TEST_FOUR; }
#endif
""")

    def __init__(self, i: Item) -> None:
        self.i = i

    def get(self) -> int:
        return self.i.n * __emit_cpp__[int]("this->raw()")
