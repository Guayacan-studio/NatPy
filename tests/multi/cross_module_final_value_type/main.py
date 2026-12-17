# Entry module: read attributes of a module-level Final[value_type] constant
# imported from another module. Must compile with `.` access, not `->`.
from __future__ import annotations
from colors import BLACK, WHITE, Color


def sum_channels(c: Color) -> float:
    return c.r + c.g + c.b


def __main__() -> int:
    assert BLACK.r == 0.0
    assert WHITE.r == 1.0
    assert sum_channels(BLACK) == 0.0
    assert sum_channels(WHITE) == 3.0
    return 0
