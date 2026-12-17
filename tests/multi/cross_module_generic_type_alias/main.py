# Entry module: imports generic type aliases from defs and uses them in
# annotations and function return types.
from __future__ import annotations
from defs import Pair, Triple, make_pair

def identity_pair(x: int, y: int) -> Pair[int]:
    return (x, y)

p: Pair[int] = identity_pair(1, 2)

def __main__() -> int:
    assert p == (1, 2)

    # Use the module-level function that itself returns Pair[int]
    p2: Pair[int] = make_pair(10, 20)
    assert p2 == (10, 20)

    t: Triple[str] = ("a", "b", "c")
    assert t == ("a", "b", "c")
    return 0
