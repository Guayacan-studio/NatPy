# Syntax NatPy rejects before anything else: each line's exact diagnostics.
from __future__ import annotations


async def coroutine() -> int:  # ERR 'async def' is not supported
    return 1


class Imports:
    import math  # ERR imports are only allowed at module level
