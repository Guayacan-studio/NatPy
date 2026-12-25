from __future__ import annotations

from array import Grid, array, make
from importer import imports_the_name
from shadows import handled, length
from shadows import list as OwnList
from state import Label, board, handler


def stores(a: array) -> str:
    out = board.label.show(5)
    a[1] = 7
    return out + " " + board.label.text


def reads(a: array) -> str:
    return board.label.show(a[1]) + " " + board.label.text


def reads_grid(g: Grid) -> str:
    return board.label.show(g[1]) + " " + board.label.text


def swallow(n: int) -> str:
    try:
        return str(1 // n)
    except Exception:
        return "zero"


def __main__() -> int:
    a = make(3)
    print(stores(a))
    board.label = Label("old")
    print(reads(a))
    board.label = Label("old")
    print(length(OwnList()))
    print(reads_grid(Grid()))
    print(imports_the_name(1), imports_the_name(0))
    print(handler(1))
    print("caught " + swallow(0))
    print(handled(0, True))
    try:
        print(handled(0, False))
    except ZeroDivisionError:
        print("own missed")
    return 0
