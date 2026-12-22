# natpy-test: kind=error expect=error
# summary: a quoted annotation is rejected with the unquoted spelling, which may name a class declared later
# exercises: 01-type-system/nullability.md
# expect-error: a string cannot be used as a type expression: write 'Node | None' without the quotes
from __future__ import annotations


class Tree:
    root: "Node | None" = None


class Node:
    pass


def __main__() -> int:
    return 0
