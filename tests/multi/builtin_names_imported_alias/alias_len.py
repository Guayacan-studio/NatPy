from __future__ import annotations

from helpers import grow_to as len


def grows_then_reads() -> int:
    # `len` grows the list it is handed: index 50000 exists afterwards.
    xs = [1, 2, 3]
    n = len(xs)
    xs[0] = 99
    return xs[50000] + n + xs[0]
