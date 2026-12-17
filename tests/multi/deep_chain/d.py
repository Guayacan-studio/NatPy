# `deep_chain`: leaf module of a transitive import chain a -> b -> c -> d.
from __future__ import annotations


class D:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value
