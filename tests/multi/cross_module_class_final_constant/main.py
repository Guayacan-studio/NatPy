from __future__ import annotations
from palette import Color, Colors, Limits, own_module_read


def sum_channels(c: Color) -> float:
    return c.r + c.g + c.b


def __main__() -> int:
    assert Colors.gray.r == 0.5
    assert Colors.gray.a == 1.0
    assert Colors.white.r == 1.0
    assert Colors.black.b == 0.0
    assert Limits.max_items == 1073741823
    assert Limits.epsilon == 0.25

    # Passed across the boundary as an ordinary value.
    assert sum_channels(Colors.white) == 3.0
    assert sum_channels(Colors.black) == 0.0

    # Bound to a local, compared structurally.
    bound: Color = Colors.gray
    assert bound == Color(0.5, 0.5, 0.5, 1.0)
    assert bound != Colors.white

    assert own_module_read() == 0.75
    return 0
