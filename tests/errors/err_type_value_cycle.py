# natpy-test: kind=error expect=error error-stage=resolve
# summary: a class cannot name the `type[C]` of a class that has to be defined after it
# expect-error: class 'Node' names 'type[Leaf]' in a field or signature, and 'Leaf' needs 'Node' to be defined first
from __future__ import annotations


class Node:
    child: type[Leaf] | None = None


class Leaf(Node):
    pass


def __main__() -> int:
    return 0
