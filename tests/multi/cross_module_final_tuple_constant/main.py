from __future__ import annotations
import shapes
from typing import Final
from shapes import CROSS, ORIGIN, SIZES, STATIONS, Probe, norm2

# The importer's own constants fold the imported tuples' lengths.
BY_NAME: Final = len(STATIONS) * len(SIZES)
BY_MODULE: Final = len(shapes.STATIONS) + len(shapes.CROSS) + shapes.CORNERS
LOCAL: Final = ((1, 2), (3, 4))
MIXED: Final = len(LOCAL) * len(STATIONS)


def __main__() -> int:
    assert BY_NAME == 12
    assert BY_MODULE == 4 + 2 + 8
    assert MIXED == 8
    assert len(shapes.SIZES) == 3
    assert shapes.CORNERS == 8

    assert STATIONS[1] == (-0.45, 1.0)
    assert shapes.STATIONS[3] == (1.0, 0.0)
    assert CROSS == shapes.CROSS
    assert SIZES == (3, 5, 8)
    assert ORIGIN == (0.0, 0.0)

    # Runtime indices, negative and out of range.
    i = 2
    assert SIZES[i] == 8
    assert shapes.SIZES[i] == 8
    assert STATIONS[i - 1][1] == 1.0
    assert shapes.STATIONS[-i][0] == 0.45
    size_sum = 0
    for k in range(len(SIZES)):
        size_sum += SIZES[k] + shapes.SIZES[k]
    assert size_sum == 32
    assert shapes.SIZES[-1] == 8
    assert shapes.size_at(-3) == 3
    caught = False
    try:
        shapes.size_at(3)
    except IndexError:
        caught = True
    assert caught

    # A tuple Final as a parameter default declared in another module.
    assert norm2() == 0.0
    assert norm2((3.0, 4.0)) == 25.0
    p = Probe()
    assert p.origin == (0.0, 0.0)
    assert p.dist2() == 0.0
    assert p.dist2((1.0, 2.0)) == 5.0
    assert Probe((1.0, 1.0)).dist2() == 2.0

    total = 0.0
    for x, y in STATIONS:
        total += x + y
    assert total == 2.0
    return 0
