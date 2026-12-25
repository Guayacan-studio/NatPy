from __future__ import annotations

from collections.abc import Callable
from typing import final


@final
class Label:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text

    def show(self, k: int) -> str:
        return self.text + str(k)


@final
class Board:
    label: Label

    def __init__(self) -> None:
        self.label = Label("old")


board: Board = Board()


def nine(k: int) -> int:
    return 9


def eight(k: int) -> int:
    global handler
    handler = nine
    return 8


handler: Callable[[int], int] = eight
