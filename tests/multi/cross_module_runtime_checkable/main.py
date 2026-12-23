import boats
from proto import show
from shapes import Ship


class Here:
    def draw(self) -> str:
        return "here"


class Launch(boats.Boat):
    pass


def __main__() -> int:
    print(show(Ship()), show(Here()), show(boats.Boat()), show(Launch()), show(3))
    return 0
