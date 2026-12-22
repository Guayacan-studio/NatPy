NAME: str = "square"


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side


def area(square: Square) -> int:
    return square.side * square.side
