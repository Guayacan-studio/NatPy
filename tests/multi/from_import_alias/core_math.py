# `from_import_alias`: one of two modules that each define a `Token`. They must
# never collide (different NatPy::<module> namespaces), per modules.md §1.
from __future__ import annotations


class Token:
    id: int

    def __init__(self, id: int) -> None:
        self.id = id
