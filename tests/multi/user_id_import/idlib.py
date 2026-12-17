# A module that defines its own `id`.
from __future__ import annotations


def id(x: int) -> int:
    return x * 100


def mine(x: int) -> int:
    return id(x) + 1 - 1
