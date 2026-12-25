# Syntax NatPy rejects before anything else: each line's exact diagnostics.
from __future__ import annotations


async def coroutine() -> int:  # ERR 'async def' is not supported
    return 1


class Imports:
    import math  # ERR imports are only allowed at module level


def patterns(x: object) -> None:
    match x:  # ERR 'match' statements are not supported
        case None | True:
            pass
        case [first, *_]:
            pass
        case {"a": 1, "b": 2, **rest}:
            pass
        case Imports(1, x=2):
            pass
        case (1 | 2) as y:
            pass
        case _:
            pass
