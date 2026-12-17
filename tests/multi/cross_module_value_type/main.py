# Entry module: use a value type imported from another module. It must stay a
# flat struct across the module boundary (const-ref parameter passing).
from __future__ import annotations
from geometry import Point2D

def sum_coords(p: Point2D) -> float:
    return p.x + p.y

pt: Point2D = Point2D(1.0, 2.0)

def __main__() -> int:
    assert sum_coords(pt) == 3.0
    return 0
