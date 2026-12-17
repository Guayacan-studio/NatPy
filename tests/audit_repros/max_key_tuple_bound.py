# max() with a key returning a tuple: "type argument 'Task' does not satisfy the bound '_SupportsLessThan' of
# type parameter 'T' of 'max'" -- with key= the items need no ordering, and fixed tuples compare in CPython.
# CPython prints: b
from __future__ import annotations


class Task:
    name: str
    prio: int

    def __init__(self, name: str, prio: int) -> None:
        self.name = name
        self.prio = prio


def __main__() -> int:
    ts = [Task("a", 1), Task("b", 5), Task("c", 5)]
    print(max(ts, key=lambda t: (t.prio, t.name < "c")).name)
    return 0
