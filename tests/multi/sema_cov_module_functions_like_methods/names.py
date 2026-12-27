from __future__ import annotations

from collections.abc import Iterator


def keys() -> Iterator[str]:
    return iter(["a"])


def items(d: dict[str, int]) -> Iterator[str]:
    return iter(d)
