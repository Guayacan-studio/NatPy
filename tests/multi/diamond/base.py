# `diamond`: the shared base imported by both `left` and `right`, and by `top`.
# The import graph is a DAG (a diamond), not a cycle.
from __future__ import annotations


class Base:
    id: int

    def __init__(self, id: int) -> None:
        self.id = id
