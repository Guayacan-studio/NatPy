# natpy-test: kind=error expect=error error-stage=check
# summary: a nested def that names a captured reference parameter in `nonlocal` is rejected at check time, so a returned closure can never capture a parameter the refcount-elision pass left out of its tracked names
# exercises: control-flow.md §2
# expect-error: closures cannot mutate a captured outer variable
from __future__ import annotations
from typing import Callable


class Node:
    val: int

    def __init__(self, val: int) -> None:
        self.val = val


def make_reader(p: Node) -> Callable[[], int]:
    def read() -> int:
        nonlocal p
        return p.val          # only reads p, but `nonlocal` asks for the outer cell

    return read


def __main__() -> int:
    return make_reader(Node(1))()
