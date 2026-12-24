from enum import Enum


class Color(Enum):
    RED = "red"


class Shape:
    color: Color

    def __init__(self, color: Color = Color.RED) -> None:
        self.color = color
