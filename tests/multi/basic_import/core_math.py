# Part of the multi-module test project `basic_import`.
# Defines a reference type consumed by another module via `import`.
from __future__ import annotations


class Token:
    id: int

    def __init__(self, id: int) -> None:
        self.id = id
