# Entry module of `module_missing_attribute_error`.
import math
import os
import shapes
import shapes as s


def __main__() -> int:
    # Members: declarations, a re-export, a submodule.
    sq = shapes.Square(3)
    print(shapes.area(sq), shapes.SIDES, shapes.double(2), s.SIDES, math.pi > 3.0, os.path.basename("a/b"))
    # Not members.
    print(shapes.perimeter(sq))
    c = shapes.Circle(1)
    print(shapes.SIDE)
    shapes.print("x")
    print(s.gone)
    print(math.tau2)
    return 0
