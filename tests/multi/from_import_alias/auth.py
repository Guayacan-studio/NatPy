# `from_import_alias`: the second module defining a `Token`. Imported under an
# alias by the entry module.
from __future__ import annotations


class Token:
    id: int

    def __init__(self, id: int) -> None:
        self.id = id
