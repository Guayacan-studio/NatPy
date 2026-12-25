from __future__ import annotations

from typing import final

from state import Label, board


@final
class list:
    n: int

    def __init__(self) -> None:
        self.n = 3

    def __len__(self) -> int:
        board.label = Label("length")
        return self.n + 1


# `except Exception` below names this class, not the builtin: it catches nothing else.
class Exception(ValueError):
    pass


def length(xs: list) -> str:
    return board.label.show(len(xs)) + " " + board.label.text


def handled(n: int, own: bool) -> str:
    try:
        if own:
            raise Exception("mine")
        return str(1 // n)
    except Exception:
        return "own caught"
