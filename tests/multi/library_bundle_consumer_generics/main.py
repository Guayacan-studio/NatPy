# Fixture for tests/harness/test_library_bundle_generics_kwonly_e2e.py --
# imports library_bundle_producer_generics/genlib/pair.py exclusively
# through a `--lib` precompiled bundle, never with the producer's own
# source on its module search path (same isolation contract as
# library_bundle_consumer/main.py). Instantiates the generic free function
# and generic class from an entirely separate compilation -- proving the
# bundle's exported header (the only vehicle for a generic body,
# library-bundles.md §2/§3) actually carries a correctly-shaped keyword-only
# bundle struct across the boundary, for all three shapes
# genlib/pair.py declares.
from __future__ import annotations

from genlib.pair import Box, Echo, echoed, make_pair


class Louder(Echo):
    pass


def __main__() -> int:
    p1: tuple[int, int] = make_pair(1, second=2)
    assert p1 == (1, 2)

    b: Box[int] = Box(10)
    assert b.combine(extra=5) == 10
    assert b.combine(extra=5, factor=2) == 10

    r: tuple[int, str] = b.zip_with(other="x")
    assert r == (10, "x")

    louder = Louder()
    assert echoed(Echo()) == 3 and echoed(louder) == 3
    assert louder.same("x") == "x" and Louder.also(4) == 4

    total: int = p1[0] + p1[1] + b.combine(extra=5) + b.combine(extra=5, factor=2) + r[0]
    print(total)
    return 0
