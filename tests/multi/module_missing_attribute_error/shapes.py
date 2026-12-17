# Part of `module_missing_attribute_error`: the members `main` may reach.
from helpers import double

SIDES: int = 4


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side


def area(s: Square) -> int:
    return double(s.side) * s.side // 2
