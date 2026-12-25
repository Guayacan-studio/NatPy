# natpy-test: kind=error expect=error
# summary: a class with a bare `__iter__` is only auto-nominalized as Iterable[T]
#   (interface.cpp's synthesize_structural_iterable_bases) when that method's return type
#   resolves to exactly the well-known `Iterator[T]` shape (module identity, not spelling --
#   AGENTS.md). An `__iter__` returning an iterator class of its own (one that does not derive
#   from Iterator) drives a `for`, but is left alone by synthesis, and passing
#   such a class where `Iterable[T]` is declared still has no nominal relation to cast from --
#   checker.cpp's maybe_mark_covariant_view/structural_iterable_conformance_violation rejects it
#   with a clear diagnostic instead of falling through to codegen's raw static_cast failure.
# exercises: 03-semantics/generic-variance.md, 04-compiler-internals/known-gaps.md #5
# expect-error: does not derive
from __future__ import annotations

from typing import Iterable


class iscw__Item:
    pass


class iscw__Cursor:
    def __next__(self) -> bool:
        return False

    def __value__(self) -> iscw__Item:
        return iscw__Item()


class iscw__NotReallyIterable:
    def __iter__(self) -> iscw__Cursor:  # not Iterator[T]-shaped -- synthesis does not apply
        return iscw__Cursor()


def iscw__count(items: Iterable[iscw__Item]) -> int:
    n = 0
    for _ in items:
        n += 1

    return n


def __main__() -> int:
    g = iscw__NotReallyIterable()
    print(iscw__count(g))
    return 0
