# natpy-test: kind=error expect=error error-stage=check
# summary: a nested def declaring `global x` while an enclosing function also binds x (here a parameter) is rejected at check time, because the closure would capture the enclosing binding instead of reading the module variable
# exercises: control-flow.md §2a
# expect-error: declares 'p' global, but an enclosing function also binds 'p'
from __future__ import annotations
from typing import Callable


class Node:
    val: int

    def __init__(self, val: int) -> None:
        self.val = val


p: Node = Node(100)


def make_reader(p: Node) -> Callable[[], int]:
    def read() -> int:
        global p
        return p.val          # CPython reads the module variable; the closure would capture the parameter

    return read


def __main__() -> int:
    return make_reader(Node(1))()
