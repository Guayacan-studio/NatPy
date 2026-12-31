# Fixture for tests/harness/test_library_bundle_e2e.py -- imports
# library_bundle_producer/mypkg/shapes.py exclusively through a `--lib`
# precompiled bundle (see the driving script), never with the producer's
# own source on its module search path.
from __future__ import annotations

from mypkg.shapes import Grid
from mypkg.shapes import Point


def __main__() -> int:
    p: Point = Point(3, 4)
    assert p.total() == 7
    # a class-body type alias, resolved from the bundle's interface
    assert Grid.row_key() == "row"
    assert Grid.AP.row == "row"
    assert Grid.AP.column == "column"
    match p:
        case Point(4, x):
            assert x == 3
        case _:
            assert False, "the positions of Point are those of its __match_args__"
    print(p.total())
    return 0
