"""Names `Item` nowhere: only the constraint of its bound does."""

from __future__ import annotations

from moves import Moves


def kind[T: Moves](a: T) -> int:
    return 1
