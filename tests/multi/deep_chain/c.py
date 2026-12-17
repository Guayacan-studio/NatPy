# `deep_chain`: imports the leaf `d` and exposes a type built on top of it.
from __future__ import annotations
from d import D


class C:
    inner: D

    def __init__(self, v: int) -> None:
        self.inner = D(v)
