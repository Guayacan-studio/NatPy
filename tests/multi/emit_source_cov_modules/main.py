from __future__ import annotations
import lib
from lib import loose, pick as choose, wide as broad, TABLE as rows
from collections.abc import Callable
def caught() -> str:
    try:
        raise lib.E1("x")
    except (lib.E1, ValueError) as e:
        return str(e)
def alone() -> int:
    try:
        raise lib.E1("x")
    except lib.E1:
        return choose(4, 5)
def tables(n: int) -> int:
    t = 0
    for i in range(3):
        t += lib.TABLE[i] + rows[i] + loose[i] + lib.loose[i]
    return t + lib.TABLE[n] + rows[n - 1] + loose[n]
def hidden(lib: list[int], box: Box2) -> int:
    return lib.count(1) + box.items[0]
class Box2:
    items: list[int]
    def __init__(self) -> None:
        self.items = [3]
def generic() -> str:
    f: Callable[[int, int], int] = choose
    return choose("a", "b") + broad(1) + broad("z") + str(f(1, 2)) + str(lib.pick(8, 9)) + lib.wide(3)
def __main__() -> int:
    print(caught(), alone(), tables(1), hidden([1, 1], Box2()), generic(), len(lib.Box().items))
    return 0
